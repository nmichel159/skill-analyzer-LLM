import os
import json
import re
import time
import queue
import threading
import concurrent.futures
from dotenv import load_dotenv
from openai import OpenAI
from jinja2 import Template
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sentence_transformers import SentenceTransformer, util

from database.models import RealSkill, SimilarityMatrix

load_dotenv()

class SimilarityRefiner:
    def __init__(self, db_url):
        self.engine = create_engine(db_url, pool_size=20, max_overflow=80)
        self.Session = sessionmaker(bind=self.engine)
        
        self.client = OpenAI(
            api_key=os.getenv("OPENAI_API_KEY"),
            base_url=os.getenv("OPENAI_BASE_URL")
        )
        self.model = os.getenv("LLM_MODEL")
        
        # Použijeme model priamo v pamäti, aby sme sa vyhli chybám v ChromaDB
        print("⏳ Načítavam embedding model (all-MiniLM-L6-v2)...")
        self.embed_model = SentenceTransformer('all-MiniLM-L6-v2')
        
        self.current_dir = Path(__file__).resolve().parent
        self.prompt_path = self.current_dir / "prompts" / "similarity_refinement.txt"

    def dispatcher(self, task_queue, request_queue, batch_size, num_workers, threshold):
        session = self.Session()
        try:
            # 1. Načítanie všetkých skillov
            skills = session.query(RealSkill).all()
            print(f"📋 1. Načítaných {len(skills)} skillov z SQL.")

            if not skills:
                print("❌ Žiadne skilly v DB.")
                task_queue.put(None)
                return

            # 2. Výpočet embeddingov pre všetko (rýchle v pamäti)
            print("🧬 2. Generujem embeddingy pre porovnanie...")
            definitions = [s.definition for s in skills]
            embeddings = self.embed_model.encode(definitions, convert_to_tensor=True)

            # 3. Nájdenie všetkých dvojíc a ich vzdialeností
            print(f"📐 3. Počítam vzdialenosti (threshold distance <= {threshold})...")
            all_candidate_pairs = []
            
            # Matica podobnosti (cosine similarity)
            cosine_scores = util.cos_sim(embeddings, embeddings)

            for i in range(len(skills)):
                for j in range(i + 1, len(skills)):
                    sim = cosine_scores[i][j].item()
                    dist = 1 - sim
                    
                    # LOGOVANIE KAŽDEJ DVOJICE (voliteľné - ak ich je veľa, bude to spam)
                    # print(f"🔍 {skills[i].name} vs {skills[j].name} | Dist: {dist:.4f}")

                    if dist <= threshold:
                        all_candidate_pairs.append({
                            "id_a": skills[i].id, "name_a": skills[i].name, "def_a": skills[i].definition,
                            "id_b": skills[j].id, "name_b": skills[j].name, "def_b": skills[j].definition,
                            "dist": dist
                        })

            # 4. Usporiadanie podľa vzdialenosti (najpodobnejšie prvé)
            all_candidate_pairs.sort(key=lambda x: x['dist'])
            print(f"📊 4. Nájdených {len(all_candidate_pairs)} kandidátov pod thresholdom.")

            # 5. Odstránenie tých, čo už sú v tabuľke SimilarityMatrix
            print("🧹 5. Filtrujem dvojice, ktoré už sú v DB...")
            final_pairs = []
            for p in all_candidate_pairs:
                exists = session.query(SimilarityMatrix).filter_by(
                    skill_a_id=p['id_a'], skill_b_id=p['id_b']
                ).first()
                
                if not exists:
                    final_pairs.append(p)
            
            print(f"🚀 6. Finálny počet nových dvojíc na spracovanie cez LLM: {len(final_pairs)}")

            # 6. Batchovanie a odosielanie workerom
            workers_finished = 0
            pair_idx = 0
            
            while workers_finished < num_workers:
                msg = request_queue.get()
                if msg == "READY":
                    if pair_idx >= len(final_pairs):
                        task_queue.put(None)
                        workers_finished += 1
                    else:
                        batch = final_pairs[pair_idx : pair_idx + batch_size]
                        pair_idx += batch_size
                        print(f"📦 Odosielam batch {len(batch)} dvojíc...")
                        task_queue.put(batch)
                request_queue.task_done()

        finally:
            session.close()

    def worker_process(self, task_queue, request_queue, stats):
        session = self.Session()
        try:
            with open(self.prompt_path, 'r', encoding='utf-8') as f:
                template = Template(f.read())

            while True:
                request_queue.put("READY")
                batch = task_queue.get()
                if batch is None: break
                
                rendered_prompt = template.render(pairs_batch=batch)
                try:
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": rendered_prompt}],
                        temperature=0.0
                    )
                    
                    raw = response.choices[0].message.content
                    match = re.search(r'(\[.*\])', raw, re.DOTALL)
                    
                    if match:
                        results = json.loads(match.group(1))
                        for res in results:
                            score = float(res.get("score", 0))
                            # Pravidlo: pod 0.5 vrátane = 0
                            final_score = 0.0 if score <= 0.5 else score
                            
                            new_row = SimilarityMatrix(
                                skill_a_id=res['id_a'],
                                skill_b_id=res['id_b'],
                                similarity=final_score
                            )
                            session.add(new_row)
                        session.commit()
                except Exception as e:
                    print(f"❌ LLM Error: {e}")
                    session.rollback()

                with stats['lock']:
                    stats['processed'] += len(batch)
                    print(f"✅ Spracovaných: {stats['processed']} dvojíc.")

                task_queue.task_done()
        finally:
            session.close()

def run_processor(batch_size=10, num_workers=1, threshold=0.8):
    db_url = os.getenv("DATABASE_URL")
    refiner = SimilarityRefiner(db_url)
    
    task_queue = queue.Queue(maxsize=50)
    request_queue = queue.Queue(maxsize=num_workers)
    stats = {'processed': 0, 'start': time.time(), 'lock': threading.Lock()}

    print(f"🏁 Štart Stage 070 (Threshold: {threshold})")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(refiner.dispatcher, task_queue, request_queue, batch_size, num_workers, threshold)
        for _ in range(num_workers):
            executor.submit(refiner.worker_process, task_queue, request_queue, stats)

    print("🏁 Stage 070 dokončená.")