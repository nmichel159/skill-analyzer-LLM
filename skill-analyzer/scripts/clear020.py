import os
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from pathlib import Path
from dotenv import load_dotenv

# 1. Dynamické nastavenie cesty k rootu projektu, aby fungovali importy
current_script_path = Path(__file__).resolve()
project_root = current_script_path.parents[1]  # scripts -> root
sys.path.append(str(project_root))

# Importy tvojich modelov z root priečinka
try:
    from database.models import Skill, EscoSkill
except ImportError:
    print("❌ Chyba: Nepodarilo sa nájsť database.models. Spúšťaš skript zo správneho priečinka?")
    sys.exit(1)

# Načítanie .env z rootu
load_dotenv(project_root / ".env")

def clear_stage_020():
    """
    Resetuje zmeny vykonané v PostgreSQL (Docker):
    1. V tabuľke 'skills' nastaví esco_skill_id na NULL a status na 1.
    2. Úplne vymaže obsah tabuľky 'esco_skills'.
    """
    
    # Získanie URL z .env
    db_url = os.getenv("DATABASE_URL")
    
    if not db_url:
        print("❌ Error: DATABASE_URL not found in .env file.")
        return

    # Vytvorenie pripojenia k PostgreSQL
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        print(f"🧹 Starting Clear Stage 020 on PostgreSQL...")

        # 1. Resetovanie tabuľky SKILLS
        # Vrátime status na 1 (pripravené na spracovanie) a vymažeme prepojenie na ESCO
        updated_skills = session.query(Skill).filter(Skill.status >= 2).update(
            {Skill.esco_skill_id: None, Skill.status: 1},
            synchronize_session=False
        )
        print(f"  - Table 'skills': {updated_skills} records reset to status 1.")

        # 2. Vymazanie tabuľky ESCO_SKILLS (TRUNCATE v Postgres je efektívnejší)
        # Použijeme CASCADE, ak by existovali iné cudzie kľúče
        session.execute(text("TRUNCATE TABLE esco_skills RESTART IDENTITY CASCADE;"))
        print(f"  - Table 'esco_skills': All records deleted and ID sequence reset.")

        session.commit()
        print("✅ Stage 020 cleared successfully in PostgreSQL.")

    except Exception as e:
        session.rollback()
        print(f"❌ Error during clearing: {e}")
    finally:
        session.close()

if __name__ == "__main__":
    # Malá kontrola pred spustením
    confirm = input("Are you sure you want to CLEAR all processed skills in PostgreSQL? (y/n): ")
    if confirm.lower() == 'y':
        clear_stage_020()
    else:
        print("Operation cancelled.")