import os
import time
import queue
import threading
import concurrent.futures
import chromadb
from chromadb.utils import embedding_functions
from dotenv import load_dotenv
from pathlib import Path
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

# Import tvojich modelov
from database.models import RealSkill

load_dotenv()

class RealSkillEmbedder:
    def __init__(self, db_url):
        self.engine = create_engine(
            db_url,
            pool_size=20,
            max_overflow=80,
            pool_timeout=30
        )
        self.Session = sessionmaker(bind=self.engine)
        
        # Inicializácia ChromaDB
        self.chroma_client = chromadb.PersistentClient(
            path=os.getenv("CHROMA_DB_DIR", "./data/vector_stores")
        )
        self.emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="all-MiniLM-L6-v2"
        )
        self.collection = self.chroma_client.get_or_create_collection(
            name="real_skills_collection", 
            embedding_function=self.emb_fn
        )

    def get_total_pending(self):
        """Zistí celkový počet RealSkill so statusom 3."""
        session = self.Session()
        try:
            return session.query(func.count(RealSkill.id)).filter(RealSkill.status == 3).scalar()
        finally:
            session.close()

    def dispatcher(self, task_queue, request_queue, limit, num_workers):
        """Vyberá status 3, prepína na 4."""
        session = self.Session()
        try:
            workers_finished = 0
            while workers_finished < num_workers:
                msg = request_queue.get()
                if msg == "READY":
                    skills = session.query(RealSkill).filter(RealSkill.status == 3).limit(limit).all()
                    if not skills:
                        task_queue.put(None) 
                        workers_finished += 1
                    else:
                        skill_ids = [s.id for s in skills]
                        batch_data = [{"id": s.id, "name": s.name, "definition": s.definition} for s in skills]
                        
                        # Označenie že sa na tom pracuje (status 4)
                        session.query(RealSkill).filter(RealSkill.id.in_(skill_ids)).update({"status": 4}, synchronize_session='fetch')
                        session.commit()
                        task_queue.put(batch_data)
                request_queue.task_done()
        finally:
            session.close()

    def worker_process(self, task_queue, request_queue, stats):
        """Vytvorí embeddingy v ChromaDB a prepne RealSkill na status 5."""
        session = self.Session()
        try:
            while True:
                request_queue.put("READY")
                batch_data = task_queue.get()
                if batch_data is None: break
                
                try:
                    # ChromaDB batch zápis
                    ids = [str(item['id']) for item in batch_data]
                    documents = [item['definition'] for item in batch_data]
                    metadatas = [{"name": item['name']} for item in batch_data]

                    # Pridanie do vektorovej DB (ChromaDB automaticky vygeneruje embeddingy cez emb_fn)
                    self.collection.add(
                        ids=ids,
                        documents=documents,
                        metadatas=metadatas
                    )

                    # Update statusu na 5 (Hotovo)
                    db_ids = [item['id'] for item in batch_data]
                    session.query(RealSkill).filter(RealSkill.id.in_(db_ids)).update({"status": 5}, synchronize_session='fetch')
                    session.commit()
                    
                    with stats['lock']:
                        stats['processed'] += len(batch_data)
                        elapsed = time.time() - stats['start']
                        avg_time = elapsed / stats['processed']
                        remaining = max(0, stats['total'] - stats['processed'])
                        eta_str = time.strftime("%H:%M:%S", time.gmtime(remaining * avg_time))
                        
                        print(f"  - Progress: {stats['processed']}/{stats['total']} | Avg: {avg_time:.2f}s/batch | ETA: {eta_str}")

                except Exception as e:
                    session.rollback()
                    db_ids = [item['id'] for item in batch_data]
                    session.query(RealSkill).filter(RealSkill.id.in_(db_ids)).update({"status": 3}, synchronize_session='fetch')
                    session.commit()
                    print(f"❌ Worker error: {e}")
                finally:
                    task_queue.task_done()
        finally:
            session.close()

def run_processor(batch_size=10, num_workers=2, **kwargs):
    db_url = os.getenv("DATABASE_URL")
    embedder = RealSkillEmbedder(db_url)
    
    total = embedder.get_total_pending()
    if total == 0:
        print("✅ No RealSkills to embed (status=3).")
        return

    task_queue = queue.Queue(maxsize=num_workers)
    request_queue = queue.Queue(maxsize=num_workers)
    stats = {
        'processed': 0,
        'total': total,
        'start': time.time(),
        'lock': threading.Lock()
    }

    print(f"🚀 Starting Stage 060: Real Skill Embedding | Pending: {total}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers + 1) as executor:
        executor.submit(embedder.dispatcher, task_queue, request_queue, batch_size, num_workers)
        for _ in range(num_workers):
            executor.submit(embedder.worker_process, task_queue, request_queue, stats)

    print("✅ Stage 060 complete.")