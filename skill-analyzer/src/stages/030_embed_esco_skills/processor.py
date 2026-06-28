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
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

# Importy tvojich modelov
from database.models import EscoSkill

load_dotenv()

class EscoEmbedder:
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
        
        self.current_dir = Path(__file__).resolve().parent
        self.prompt_path = self.current_dir / "prompts" / "generate_definitions.txt"

    def get_total_pending(self):
        """Zistí celkový počet zostávajúcich záznamov so statusom 1."""
        session = self.Session()
        try:
            return session.query(func.count(EscoSkill.id)).filter(EscoSkill.status == 1).scalar()
        finally:
            session.close()

    def dispatcher(self, task_queue, request_queue, limit, num_workers):
        session = self.Session()
        try:
            workers_finished = 0
            while workers_finished < num_workers:
                msg = request_queue.get()
                if msg == "READY":
                    skills = session.query(EscoSkill).filter(EscoSkill.status == 1).limit(limit).all()
                    if not skills:
                        task_queue.put(None) 
                        workers_finished += 1
                    else:
                        skill_ids = [s.id for s in skills]
                        batch_data = [{"id": s.id, "skill": s.esco_skill_name} for s in skills]
                        session.query(EscoSkill).filter(EscoSkill.id.in_(skill_ids)).update({"status": 2}, synchronize_session='fetch')
                        session.commit()
                        task_queue.put(batch_data)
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
                batch_data = task_queue.get()
                if batch_data is None: break
                
                try:
                    rendered_prompt = template.render(skills_batch=batch_data)
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": rendered_prompt}],
                        temperature=0.0
                    )
                    
                    raw_content = response.choices[0].message.content
                    json_match = re.search(r'(\[.*\])', raw_content, re.DOTALL)
                    results = json.loads(json_match.group(1)) if json_match else json.loads(raw_content)

                    for res in results:
                        db_esco = session.query(EscoSkill).filter(EscoSkill.id == res.get("id")).first()
                        if db_esco:
                            db_esco.definition = res.get("usage")
                            db_esco.status = 3
                    
                    session.commit()
                    
                    with stats['lock']:
                        stats['processed'] += len(batch_data)
                        elapsed = time.time() - stats['start']
                        avg_time = elapsed / stats['processed']
                        remaining_count = stats['total_to_process'] - stats['processed']
                        # Ošetrenie záporných hodnôt ak by sa pridali dáta počas behu
                        remaining_count = max(0, remaining_count) 
                        eta_seconds = remaining_count * avg_time
                        
                        # Formátovanie času na minúty/sekundy
                        eta_str = time.strftime("%H:%M:%S", time.gmtime(eta_seconds))
                        
                        print(f"  - Progress: {stats['processed']}/{stats['total_to_process']} | Avg: {avg_time:.2f}s/def | ETA: {eta_str}")

                except Exception as e:
                    session.rollback()
                    ids = [d['id'] for d in batch_data]
                    session.query(EscoSkill).filter(EscoSkill.id.in_(ids)).update({"status": 1}, synchronize_session='fetch')
                    session.commit()
                    print(f"❌ Worker error: {e}")
                finally:
                    task_queue.task_done()
        finally:
            session.close()

def run_processor(limit=5, num_workers=3):
    db_url = os.getenv("DATABASE_URL")
    embedder = EscoEmbedder(db_url)
    
    # Zistíme si koľko nás celkovo čaká práce
    total_to_process = embedder.get_total_pending()
    
    if total_to_process == 0:
        print("✅ No ESCO skills to process (status=1).")
        return

    task_queue = queue.Queue(maxsize=num_workers)
    request_queue = queue.Queue(maxsize=num_workers)
    
    stats = {
        'processed': 0,
        'total_to_process': total_to_process,
        'start': time.time(),
        'lock': threading.Lock()
    }

    print(f"🚀 Starting Stage 030: ESCO Embedding | Pending: {total_to_process} skills")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(embedder.dispatcher, task_queue, request_queue, limit, num_workers)
        for _ in range(num_workers):
            executor.submit(embedder.worker_process, task_queue, request_queue, stats)

    print("✅ Stage 030 complete.")