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

# Importy modelov (cesta musí zodpovedať tvojej štruktúre)
from database.models import Skill, EscoSkill

load_dotenv()

class SkillRefiner:
    def __init__(self, db_url):
        # Optimalizovaný engine pre PostgreSQL a 100+ workerov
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
        
        # Cesta k promptu
        self.current_dir = Path(__file__).resolve().parent
        self.prompt_path = self.current_dir / "prompts" / "classify_skill.txt"

    def dispatcher(self, task_queue, request_queue, limit, num_workers):
        """RIADIACI (Pull-based): Čaká, kým si worker vypýta prácu."""
        session = self.Session()
        try:
            workers_finished = 0
            while workers_finished < num_workers:
                msg = request_queue.get()
                
                if msg == "READY":
                    # Vyberieme skilly so statusom 1 (nové)
                    skills = session.query(Skill).filter(Skill.status == 1).limit(limit).all()
                    
                    if not skills:
                        task_queue.put(None) # Koniec práce
                        workers_finished += 1
                    else:
                        skill_ids = [s.id for s in skills]
                        batch_data = [
                            {"id": s.id, "original_name": s.name, "transformed_name": s.standardized_name} 
                            for s in skills
                        ]
                        
                        # Zmena statusu na 2 (rozpracované)
                        session.query(Skill).filter(Skill.id.in_(skill_ids)).update({"status": 2}, synchronize_session='fetch')
                        session.commit()
                        
                        task_queue.put(batch_data)
                
                request_queue.task_done()
        finally:
            session.close()

    def worker_process(self, task_queue, request_queue, stats):
        """VÝKONNÝ: Berie balíky a volá LLM."""
        session = self.Session()
        try:
            with open(self.prompt_path, 'r', encoding='utf-8') as f:
                template = Template(f.read())

            while True:
                request_queue.put("READY")
                batch_data = task_queue.get()
                
                if batch_data is None:
                    break
                
                try:
                    # Volanie LLM
                    rendered_prompt = template.render(skills_batch=batch_data)
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=[{"role": "user", "content": rendered_prompt}],
                        temperature=0.0
                    )
                    
                    raw_content = response.choices[0].message.content
                    json_match = re.search(r'(\[.*\])', raw_content, re.DOTALL)
                    if not json_match: raise ValueError("Invalid JSON response from LLM")
                    results = json.loads(json_match.group(1))

                    # Zápis výsledkov
                    for res in results:
                        db_skill = session.query(Skill).filter(Skill.id == res.get("id")).first()
                        if db_skill:
                            off_name = res.get("official_name")
                            
                            # Ošetrenie ESCO tabuľky
                            esco = session.query(EscoSkill).filter_by(esco_skill_name=off_name).first()
                            if not esco:
                                esco = EscoSkill(esco_skill_name=off_name, status=1)
                                session.add(esco)
                                session.flush()

                            db_skill.esco_skill_id = esco.id
                            db_skill.status = 3 # Dokončené
                    
                    session.commit()
                    
                    with stats['lock']:
                        stats['count'] += len(batch_data)
                        elapsed = time.time() - stats['start']
                        print(f"  - Refinement OK | Total: {stats['count']} | Avg: {elapsed/stats['count']:.2f}s/skill")

                except Exception as e:
                    session.rollback()
                    # Vrátenie statusu na 1 pri chybe
                    ids = [d['id'] for d in batch_data]
                    session.query(Skill).filter(Skill.id.in_(ids)).update({"status": 1}, synchronize_session='fetch')
                    session.commit()
                    print(f"❌ Worker error: {e}")
                
                finally:
                    task_queue.task_done()
        finally:
            session.close()

def run_processor(limit=10, num_workers=2):
    """
    Hlavný vstupný bod, ktorý volá Pipeline.
    """
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL not found in .env")

    refiner = SkillRefiner(db_url)
    
    task_queue = queue.Queue(maxsize=num_workers)
    request_queue = queue.Queue(maxsize=num_workers)
    
    stats = {
        'count': 0,
        'start': time.time(),
        'lock': threading.Lock()
    }

    print(f"🚀 Pull-based Refiner (Postgres) | Workers: {num_workers} | Batch: {limit}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(refiner.dispatcher, task_queue, request_queue, limit, num_workers)
        for _ in range(num_workers):
            executor.submit(refiner.worker_process, task_queue, request_queue, stats)

    print("✅ Refinement stage finished.")