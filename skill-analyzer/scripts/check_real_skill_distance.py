import os
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sentence_transformers import SentenceTransformer, util

# Import tvojho nového modelu
from database.models import RealSkill

load_dotenv()

def calculate_real_skill_distance(id1, id2):
    # 1. Pripojenie k DB
    engine = create_engine(os.getenv("DATABASE_URL"))
    Session = sessionmaker(bind=engine)
    session = Session()

    try:
        # 2. Načítanie RealSkillov z DB
        skill1 = session.query(RealSkill).filter(RealSkill.id == id1).first()
        skill2 = session.query(RealSkill).filter(RealSkill.id == id2).first()

        if not skill1 or not skill2:
            print(f"❌ Jeden alebo obidva skilly neboli nájdené (ID: {id1}, {id2}).")
            return

        if not skill1.definition or not skill2.definition:
            print(f"❌ Skilly nemajú definície. Skontroluj, či prebehol Stage 050.")
            return

        print(f"\nSkill A (ID {id1}): {skill1.name}")
        print(f"Skill B (ID {id2}): {skill2.name}")

        # 3. Inicializácia modelu (rovnaký ako v ChromaDB)
        # Pri prvom spustení sa model stiahne (cca 80MB)
        model = SentenceTransformer('all-MiniLM-L6-v2')

        # 4. Výpočet embeddingov z definícií
        emb1 = model.encode(skill1.definition, convert_to_tensor=True)
        emb2 = model.encode(skill2.definition, convert_to_tensor=True)

        # 5. Výpočet Cosine Similarity
        cosine_scores = util.cos_sim(emb1, emb2)
        
        similarity = cosine_scores.item()
        # Cosine Distance definovaná ako 1 - Similarity
        distance = 1 - similarity

        print("=" * 50)
        print(f"📊 VÝSLEDOK POROVNANIA:")
        print(f"Podobnosť (Similarity): {similarity:.4f}  (bližšie k 1.0 = skoro rovnaké)")
        print(f"Vzdialenosť (Distance):   {distance:.4f}  (bližšie k 0.0 = skoro rovnaké)")
        print("=" * 50)
        
        if distance <= 0.2:
            print("💡 Tip: Tieto skilly sú si veľmi blízke (Threshold 0.8 ich zachytí).")
        elif distance <= 0.5:
            print("💡 Tip: Tieto skilly majú prienik (Threshold 0.5 ich zachytí).")
        else:
            print("💡 Tip: Tieto skilly sú vektorovo dosť ďaleko.")

    finally:
        session.close()

if __name__ == "__main__":
    # Tu zadaj ID tvojich RealSkillov, ktoré chceš otestovať
    # Skús zadať ID dvoch skillov, o ktorých vieš, že sú podobné
    print("Zadaj ID pre RealSkill A:")
    id_a = int(input("> "))
    print("Zadaj ID pre RealSkill B:")
    id_b = int(input("> "))
    
    calculate_real_skill_distance(id_a, id_b)