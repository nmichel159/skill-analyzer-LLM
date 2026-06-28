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

# Import tvojich modelov
from database.models import RealSkill, MetaRealSkill

load_dotenv()

class MetadataEnricher:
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
        self.prompt_path = self.current_dir / "prompts" / "metadata_enrichment.txt"

    def get_total_pending(self):
        """Počíta RealSkilly so statusom 1."""
        session = self.Session()
        try:
            return session.query(func.count(RealSkill.id)).filter(RealSkill.status == 1).scalar()
        finally:
            session.close()

    def dispatcher(self, task_queue, request_queue, limit, num_workers):
        """Vyberá RealSkill status=1 a prepína na status=2 (In Progress)."""
        session = self.Session()
        try:
            workers_finished = 0
            while workers_finished < num_workers:
                msg = request_queue.get()
                if msg == "READY":
                    # Získame skilly pripravené na spracovanie
                    skills = session.query(RealSkill).filter(RealSkill.status == 1).limit(limit).all()
                    
                    if not skills:
                        task_queue.put(None)
                        workers_finished += 1
                    else:
                        skill_ids = [s.id for s in skills]
                        batch_data = [{"id": s.id, "name": s.name} for s in skills]
                        
                        # OKAMŽITÝ UPDATE na status 2, aby ich nezobral iný worker
                        session.query(RealSkill).filter(RealSkill.id.in_(skill_ids)).update({"status": 2}, synchronize_session='fetch')
                        session.commit()
                        
                        task_queue.put(batch_data)
                request_queue.task_done()
        finally:
            session.close()

    def worker_process(self, task_queue, request_queue, stats):
        """Spracuje batch cez LLM, vytvorí MetaRealSkill a nastaví RealSkill status=3."""
        session = self.Session()
        try:
            with open(self.prompt_path, 'r', encoding='utf-8') as f:
                template = Template(f.read())

            while True:
                request_queue.put("READY")
                batch_data = task_queue.get()
                if batch_data is None:
                    break
                
                print(f"  🧠 Generating metadata for batch of {len(batch_data)} skills...")
                rendered_prompt = template.render(esco_skills_batch=batch_data)

                try:
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": rendered_prompt}],
                        temperature=0.3
                    )
                    
                    raw_content = response.choices[0].message.content
                    json_match = re.search(r'(\[.*\])', raw_content, re.DOTALL)
                    
                    if json_match:
                        results = json.loads(json_match.group(1))
                        
                        for res_item in results:
                            skill_name = res_item.get('skill')
                            # Nájdeme zodpovedajúci skill v našom batchi
                            target_skill = next((b for b in batch_data if b['name'] == skill_name), None)
                            
                            if target_skill:
                                meta_json = {k: v for k, v in res_item.items() if k != 'skill'}
                                
                                # 1. Vytvoríme nový záznam v MetaRealSkill
                                new_meta = MetaRealSkill(
                                    real_skill_id=target_skill['id'],
                                    metadata_json=meta_json,
                                    status=1 # Povedzme, že status 1 v meta znamená "hotovo"
                                )
                                session.add(new_meta)
                                
                                # 2. Upravíme status v RealSkill na 3 (Done)
                                db_skill = session.query(RealSkill).get(target_skill['id'])
                                if db_skill:
                                    db_skill.status = 3
                        
                        session.commit()
                        print(f"  ✅ Batch of {len(batch_data)} enriched and set to status 3.")

                except Exception as e:
                    print(f"❌ Error in worker batch: {e}")
                    session.rollback()
                    # Voliteľne: vrátiť status späť na 1 pri chybe
                    skill_ids = [b['id'] for b in batch_data]
                    session.query(RealSkill).filter(RealSkill.id.in_(skill_ids)).update({"status": 1}, synchronize_session='fetch')
                    session.commit()

                with stats['lock']:
                    stats['processed'] += len(batch_data)
                    print(f"📈 Progress: {stats['processed']}/{stats['total']}")

                task_queue.task_done()
        finally:
            session.close()

def run_processor(batch_size=8, num_workers=2, **kwargs):
    db_url = os.getenv("DATABASE_URL")
    enricher = MetadataEnricher(db_url)
    total = enricher.get_total_pending()
    
    if total == 0:
        print("✅ No RealSkill records with status=1 found.")
        return

    task_queue = queue.Queue(maxsize=num_workers)
    request_queue = queue.Queue(maxsize=num_workers)
    stats = {'processed': 0, 'total': total, 'start': time.time(), 'lock': threading.Lock()}

    print(f"🚀 Starting Stage 050: Metadata Enrichment | Pending (status=1): {total}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(enricher.dispatcher, task_queue, request_queue, batch_size, num_workers)
        for _ in range(num_workers):
            executor.submit(enricher.worker_process, task_queue, request_queue, stats)

    print("✅ Stage 050 complete.")