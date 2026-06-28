import os
import json
import re
import time
import queue
import threading
import concurrent.futures
import chromadb
from chromadb.utils import embedding_functions
from dotenv import load_dotenv
from openai import OpenAI
from jinja2 import Template
from pathlib import Path
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

# Import tvojich modelov
from database.models import EscoSkill, RealSkill

load_dotenv()

class RealSkillLoader:
    def __init__(self, db_url):
        self.engine = create_engine(
            db_url,
            pool_size=20,
            max_overflow=80,
            pool_timeout=30
        )
        self.Session = sessionmaker(bind=self.engine)
        
        self.client = OpenAI(
            api_key=os.getenv("OPENAI_API_KEY"),
            base_url=os.getenv("OPENAI_BASE_URL")
        )
        self.model = os.getenv("LLM_MODEL")
        
        self.chroma_client = chromadb.PersistentClient(path=os.getenv("CHROMA_DB_DIR", "./data/vector_stores"))
        self.emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name="all-MiniLM-L6-v2")
        self.collection = self.chroma_client.get_or_create_collection(
            name="real_skills_collection", 
            embedding_function=self.emb_fn
        )
        
        self.current_dir = Path(__file__).resolve().parent
        self.prompt_path = self.current_dir / "prompts" / "compare_skills.txt"

    def get_total_pending(self):
        session = self.Session()
        try:
            return session.query(func.count(EscoSkill.id)).filter(EscoSkill.status == 3).scalar()
        finally:
            session.close()

    def dispatcher(self, task_queue, request_queue, limit, num_workers):
        session = self.Session()
        try:
            workers_finished = 0
            while workers_finished < num_workers:
                msg = request_queue.get()
                if msg == "READY":
                    skills = session.query(EscoSkill).filter(EscoSkill.status == 3).limit(limit).all()
                    if not skills:
                        task_queue.put(None) 
                        workers_finished += 1
                    else:
                        skill_ids = [s.id for s in skills]
                        batch_data = [{"id": s.id, "name": s.esco_skill_name, "definition": s.definition} for s in skills]
                        
                        session.query(EscoSkill).filter(EscoSkill.id.in_(skill_ids)).update({"status": 4}, synchronize_session='fetch')
                        session.commit()
                        task_queue.put(batch_data)
                request_queue.task_done()
        finally:
            session.close()

    def worker_process(self, task_queue, request_queue, stats, k_neighbors):
        session = self.Session()
        try:
            with open(self.prompt_path, 'r', encoding='utf-8') as f:
                template = Template(f.read())

            while True:
                request_queue.put("READY")
                batch_data = task_queue.get()
                if batch_data is None:
                    break
                
                # FÁZA 1: Príprava dát pre batch
                batch_to_prompt = []
                for item in batch_data:
                    current_esco_id = item['id']
                    current_def = item['definition']

                    results = self.collection.query(
                        query_texts=[current_def],
                        n_results=k_neighbors,
                        include=["documents", "metadatas"]
                    )
                    
                    candidates_to_verify = []
                    if results and results['ids'] and len(results['ids'][0]) > 0:
                        for i in range(len(results['ids'][0])):
                            cand_real_id = results['ids'][0][i]
                            cand_name = results['metadatas'][0][i]['name']
                            cand_def = results['documents'][0][i]
                            cand_esco_id = int(results['metadatas'][0][i].get('esco_id', 0))

                            if cand_esco_id < current_esco_id:
                                candidates_to_verify.append({
                                    "id": cand_real_id,
                                    "name": cand_name,
                                    "definition": cand_def
                                })

                    if candidates_to_verify:
                        batch_to_prompt.append({
                            "esco_id": current_esco_id,
                            "name": item['name'],
                            "definition": current_def,
                            "candidates": candidates_to_verify
                        })

                # FÁZA 2: LLM Call
                llm_results_map = {}
                if batch_to_prompt:
                    print(f"  🧠 Sending BATCH of {len(batch_to_prompt)} skills to LLM...")
                    rendered_prompt = template.render(batch=batch_to_prompt)
                    
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": rendered_prompt}],
                        temperature=0.0
                    )
                    
                    raw_content = response.choices[0].message.content
                    json_match = re.search(r'(\[.*\])', raw_content, re.DOTALL)
                    try:
                        res_json_array = json.loads(json_match.group(1)) if json_match else json.loads(raw_content)
                        for result in res_json_array:
                            e_id = result.get("source_esco_id")
                            if result.get("match_found") is True:
                                llm_results_map[e_id] = int(result.get("matched_candidate_id"))
                    except (json.JSONDecodeError, ValueError, TypeError) as e:
                        print(f"❌ Error parsing LLM JSON: {e}")

                # FÁZA 3: Zápis do DB
                for item in batch_data:
                    current_esco_id = item['id']
                    db_esco = session.query(EscoSkill).filter(EscoSkill.id == current_esco_id).first()
                    matched_real_id = llm_results_map.get(current_esco_id)
                    
                    if matched_real_id:
                        # Ak sme našli zhodu, prepojíme na existujúci RealSkill
                        db_esco.real_skill_id = matched_real_id
                        db_esco.status = 5
                    else:
                        # Ak zhoda nie je, vytvárame NOVÝ RealSkill so statusom 1
                        new_real = RealSkill(
                            name=item['name'], 
                            definition=item['definition'],
                            status=1  # <--- OPRAVA: Tu nastavujeme status na 1 pre Stage 050
                        )
                        session.add(new_real)
                        session.flush() # Aby sme získali ID pre prepojenie
                        
                        db_esco.real_skill_id = new_real.id
                        db_esco.status = 6 # Označené ako "Vytvorený nový unikát"
                        
                        # Pridanie do vektorovej DB pre budúce porovnávania
                        self.collection.add(
                            ids=[str(new_real.id)],
                            documents=[item['definition']],
                            metadatas=[{"name": item['name'], "esco_id": current_esco_id}]
                        )
                
                session.commit()

                # Update stats
                with stats['lock']:
                    stats['processed'] += len(batch_data)
                    elapsed = time.time() - stats['start']
                    avg = elapsed / stats['processed'] if stats['processed'] > 0 else 0
                    remaining = max(0, stats['total'] - stats['processed'])
                    eta = time.strftime("%H:%M:%S", time.gmtime(remaining * avg))
                    print(f"📈 Progress: {stats['processed']}/{stats['total']} | Avg: {avg:.2f}s/sk | ETA: {eta}")

                task_queue.task_done()

        except Exception as e:
            print(f"❌ Worker error: {e}")
        finally:
            session.close()

# --- Globálna štartovacia funkcia ---

def run_processor(batch_size=5, num_workers=2, k_neighbors=4):
    db_url = os.getenv("DATABASE_URL")
    loader = RealSkillLoader(db_url)
    total = loader.get_total_pending()
    if total == 0: 
        print("✅ No skills to process (status=3 not found).")
        return

    task_queue = queue.Queue(maxsize=num_workers)
    request_queue = queue.Queue(maxsize=num_workers)
    stats = {'processed': 0, 'total': total, 'start': time.time(), 'lock': threading.Lock()}

    print(f"🚀 Starting Stage 040: Real Skill Loading | Pending: {total}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(loader.dispatcher, task_queue, request_queue, batch_size, num_workers)
        for _ in range(num_workers):
            executor.submit(loader.worker_process, task_queue, request_queue, stats, k_neighbors)

    print("✅ Stage 040 complete.")