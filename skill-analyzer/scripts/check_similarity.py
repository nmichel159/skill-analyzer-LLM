import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sentence_transformers import SentenceTransformer, util
from database.models import EscoSkill

load_dotenv()

def calculate_skill_distance(id1, id2):
    # 1. Pripojenie k DB
    engine = create_engine(os.getenv("DATABASE_URL"))
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        # 2. Načítanie skillov z DB
        skill1 = session.query(EscoSkill).filter(EscoSkill.id == id1).first()
        skill2 = session.query(EscoSkill).filter(EscoSkill.id == id2).first()

        if not skill1 or not skill2:
            print("❌ Jeden alebo obidva skilly neboli nájdené.")
            return

        if not skill1.definition or not skill2.definition:
            print("❌ Skilly nemajú vygenerované definície (status nie je 3).")
            return

        print(f"Skill A: {skill1.esco_skill_name}")
        print(f"Skill B: {skill2.esco_skill_name}")

        # 3. Inicializácia modelu (použijeme ten istý, čo ChromaDB)
        model = SentenceTransformer('all-MiniLM-L6-v2')

        # 4. Výpočet embeddingov
        emb1 = model.encode(skill1.definition, convert_to_tensor=True)
        emb2 = model.encode(skill2.definition, convert_to_tensor=True)

        # 5. Výpočet Cosine Similarity (vráti hodnotu od 0 do 1)
        cosine_scores = util.cos_sim(emb1, emb2)
        
        # Vzdialenosť (Distance) je často definovaná ako 1 - Similarity
        similarity = cosine_scores.item()
        distance = 1 - similarity

        print("-" * 30)
        print(f"Podobnosť (Similarity): {similarity:.4f} (1.00 je identické)")
        print(f"Vzdialenosť (Distance):   {distance:.4f} (0.00 je identické)")
        print("-" * 30)

    finally:
        session.close()

if __name__ == "__main__":
    # Tu zadaj ID, ktoré chceš porovnať
    calculate_skill_distance(10, 14)