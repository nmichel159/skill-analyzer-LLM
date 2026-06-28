import os
import shutil
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

load_dotenv()

def hard_clear():
    print("⚠️  Starting Hard Clear of all data...")

    # --- 1. VYČISTENIE POSTGRESQL ---
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("❌ DATABASE_URL not found!")
        return

    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        print("🐘 Clearing PostgreSQL tables (ESCO, Real Skills, Skills)...")
        # Pridali sme real_skills a pomocné tabuľky
        # CASCADE vyrieši závislosti, ak by nejaké ostali
        session.execute(text("""
            TRUNCATE TABLE 
                esco_skills, 
                real_skills, 
                skills,
                meta_real_skills,
                similarity_matrix
            RESTART IDENTITY CASCADE;
        """))
        session.commit()
        print("✅ PostgreSQL tables cleared.")
    except Exception as e:
        session.rollback()
        # Ak tabuľky meta_real_skills alebo similarity_matrix ešte neexistujú, 
        # TRUNCATE môže hodiť chybu. V tom prípade stačí zoznam v kóde upraviť.
        print(f"❌ Error clearing Postgres: {e}")
    finally:
        session.close()

    # --- 2. VYČISTENIE CHROMADB ---
    persist_directory = os.getenv("CHROMA_DB_DIR", "./data/vector_stores")
    
    print(f"🗑️  Clearing ChromaDB at: {persist_directory}")
    try:
        if os.path.exists(persist_directory):
            # Odstránenie celého priečinka zabezpečí totálny reset indexov
            shutil.rmtree(persist_directory)
            os.makedirs(persist_directory)
            print("✅ ChromaDB directory wiped and recreated.")
        else:
            print("ℹ️  ChromaDB directory not found, nothing to clear.")
            
    except Exception as e:
        print(f"❌ Error clearing ChromaDB: {e}")

    print("\n✨ ALL CLEAR: Your system is now empty and ready for a fresh start.")

if __name__ == "__main__":
    confirm = input("❗ Are you sure you want to DELETE ALL DATA (Postgres + Chroma)? (y/n): ")
    if confirm.lower() == 'y':
        hard_clear()
    else:
        print("Operation cancelled.")