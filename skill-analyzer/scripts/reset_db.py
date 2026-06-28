import os
import shutil
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine
from database.db_setup import Base
from database.models import Skill, EscoSkill, RealSkill, MetaRealSkill, SimilarityMatrix

load_dotenv()

def reset_database():
    db_url = os.getenv("DATABASE_URL")
    chroma_db_dir = os.getenv("CHROMA_DB_DIR", "./data/vector_stores")
    
    engine = create_engine(db_url)

    print("⚠️  WARNING: This will delete ALL SQL data AND Vector embeddings.")
    confirm = input("Are you sure you want to proceed? (y/n): ")

    if confirm.lower() == 'y':
        try:
            # 1. SQL Reset
            print("🗑️  Dropping all SQL tables...")
            Base.metadata.drop_all(engine)
            print("🏗️  Creating SQL tables nanovo...")
            Base.metadata.create_all(engine)
            
            # 2. ChromaDB Reset (vymazanie priečinka)
            if os.path.exists(chroma_db_dir):
                print(f"📁 Removing Vector Store at {chroma_db_dir}...")
                shutil.rmtree(chroma_db_dir)
                # Znovu vytvoríme prázdny priečinok, aby ChromaDB nemala problém pri štarte
                os.makedirs(chroma_db_dir)
            
            print("✅ Database and Vector Store have been reset successfully.")
        except Exception as e:
            print(f"❌ An error occurred: {e}")
    else:
        print("❌ Reset cancelled.")

if __name__ == "__main__":
    reset_database()