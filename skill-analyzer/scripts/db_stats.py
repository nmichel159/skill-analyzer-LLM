import sys
import os
from sqlalchemy import func
from sqlalchemy.orm import sessionmaker

# Pridanie rootu projektu do cesty pre importy
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.db_setup import get_engine
from database.models import SkillMetadata

def print_statistics():
    engine = get_engine()
    Session = sessionmaker(bind=engine)
    session = Session()

    total_count = session.query(SkillMetadata).count()
    if total_count == 0:
        print("❌ Žiadne metadáta na analýzu. Najprv spusti Enrichment Stage.")
        return

    print("="*50)
    print(f"📊 ŠTATISTIKY SKILLOV (Celkovo: {total_count})")
    print("="*50)

    # 1. Percentuálne zastúpenie primárneho sektoru
    print("\n🏠 PRIMÁRNE SEKTORY (Primary Sectors):")
    sectors = session.query(
        SkillMetadata.primary_sector, 
        func.count(SkillMetadata.id)
    ).group_by(SkillMetadata.primary_sector).order_by(func.count(SkillMetadata.id).desc()).all()

    for sector, count in sectors:
        percentage = (count / total_count) * 100
        print(f"  - {sector:<25} {count:>3}x ({percentage:>5.1f}%)")

    # 2. Pomery Hard vs Soft Skills
    print("\n🧠 TYPY SKILLOV (Hard vs Soft):")
    types = session.query(
        SkillMetadata.type, 
        func.count(SkillMetadata.id)
    ).group_by(SkillMetadata.type).all()

    for t_name, count in types:
        percentage = (count / total_count) * 100
        print(f"  - {t_name:<15} {count:>3}x ({percentage:>5.1f}%)")

    # 3. Sekundárne sektory (zložitejšie kvôli JSON listu)
    print("\n🌍 SEKUNDÁRNE SEKTORY (Sector Allowed - Presence):")
    # Keďže allowed_sectors je JSON list, v SQLite ho musíme spracovať v Pythone
    # alebo použiť JSON_EACH (ale v Pythone je to teraz pre teba čitateľnejšie)
    all_allowed = session.query(SkillMetadata.allowed_sectors).all()
    secondary_counts = {}
    
    for (json_list,) in all_allowed:
        if json_list:
            for s in json_list:
                secondary_counts[s] = secondary_counts.get(s, 0) + 1

    # Usporiadanie a výpis
    sorted_secondary = sorted(secondary_counts.items(), key=lambda x: x[1], reverse=True)
    for sect, count in sorted_secondary:
        print(f"  - {sect:<25} {count:>3}x")

    # 4. Riziko zastarávania (Obsolescence Risk)
    print("\n⚠️ RIZIKO ZASTARÁVANIA (Obsolescence Risk):")
    risks = session.query(
        SkillMetadata.obsolescence_risk, 
        func.count(SkillMetadata.id)
    ).group_by(SkillMetadata.obsolescence_risk).all()

    for risk, count in risks:
        print(f"  - {risk:<10} {count:>3}x")

    session.close()

if __name__ == "__main__":
    print_statistics()