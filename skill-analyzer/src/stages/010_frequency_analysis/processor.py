import os
import pandas as pd
import re
from sqlalchemy.orm import sessionmaker
from sqlalchemy import create_engine
from dotenv import load_dotenv
import sys

# Pridanie koreňového priečinka do sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../../')))

from database.models import Skill

load_dotenv()

def get_standardized_key(name):
    """Vráti čistý lowercase kľúč bez ikon a viacnásobných medzier."""
    if not isinstance(name, str): return ""
    cleaned = re.sub(r'[^a-zA-Z0-9\s\+\#\(\)\.]', '', name)
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return cleaned.strip().lower()

def run_processor(csv_path, limit=-1):
    # --- KONFIGURÁCIA Z .ENV ---
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL not found in .env")

    current_dir = os.path.dirname(__file__)
    interim_dir = os.path.abspath(os.path.join(current_dir, "../../../data/interim/"))
    txt_output_path = os.path.join(interim_dir, "skill_frequency.txt")

    os.makedirs(interim_dir, exist_ok=True)
    
    # --- PRIPOJENIE NA POSTGRESQL ---
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        if not os.path.exists(csv_path):
            raise FileNotFoundError(f"Input file not found: {csv_path}")
            
        print(f"Reading CSV: {csv_path}")
        df = pd.read_csv(csv_path)
        
        # Rozbitie a čistenie skillov
        raw_skills = df['skill'].dropna().astype(str).str.split(',')
        exploded_skills = raw_skills.explode().str.strip()
        exploded_skills = exploded_skills[exploded_skills != ""]

        stats = {}
        for original_name in exploded_skills:
            std_key = get_standardized_key(original_name)
            if not std_key: continue
            
            if std_key not in stats:
                display_name = re.sub(r'[^a-zA-Z0-9\s\+\#\(\)\.]', '', original_name).strip()
                stats[std_key] = {'display_name': display_name, 'count': 0}
            
            stats[std_key]['count'] += 1

        # Triedenie a limit
        sorted_stats = sorted(stats.items(), key=lambda item: item[1]['count'], reverse=True)
        if limit != -1:
            sorted_stats = sorted_stats[:limit]
        
        final_stats = dict(sorted_stats)

        # Export do .txt (pre kontrolu)
        with open(txt_output_path, "w", encoding="utf-8") as f:
            for std_key, data in final_stats.items():
                f.write(f"{std_key}: {data['count']}\n")

        # DB operácie v PostgreSQL
        new_records_count = 0
        skipped_records_count = 0

        print(f"Syncing {len(final_stats)} records with PostgreSQL...")
        for std_key, data in final_stats.items():
            # Hľadáme v Postgresi podľa standardized_name
            exists = session.query(Skill).filter_by(standardized_name=std_key).first()
            
            if not exists:
                new_skill = Skill(
                    name=data['display_name'],
                    standardized_name=std_key,
                    frequency=data['count'],
                    status=1
                )
                session.add(new_skill)
                new_records_count += 1
            else:
                # Ak už existuje, môžeme aktualizovať frekvenciu
                exists.frequency = data['count']
                skipped_records_count += 1
        
        session.commit()
        
        print(f"Analysis summary:")
        print(f"  - New skills added to Postgres: {new_records_count}")
        print(f"  - Existing skills updated: {skipped_records_count}")

    except Exception as e:
        session.rollback()
        print(f"❌ Error in processor: {e}")
        raise e
    finally:
        session.close()