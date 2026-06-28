import os
import chromadb
from chromadb.utils import embedding_functions
from dotenv import load_dotenv

load_dotenv()

def check_closest_skills():
    # NASTAVENIE CESTY: 
    # Ak ju nemáš v .env, zmeň './chroma_db' na reálnu cestu k tvojmu priečinku
    chroma_path = os.getenv("CHROMA_DB_DIR", "./chroma_db")
    
    if not os.path.exists(chroma_path):
        print(f"❌ Priečinok {chroma_path} neexistuje! Spusti najprv Stage 060.")
        return

    print(f"📂 Pripájanie k ChromaDB na adrese: {chroma_path}")
    client = chromadb.PersistentClient(path=chroma_path)
    
    # Musíme použiť rovnaký model ako pri ukladaní
    emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name="all-MiniLM-L6-v2"
    )

    try:
        # Skúsime získať kolekciu
        collection = client.get_collection(
            name="real_skills_collection", 
            embedding_function=emb_fn
        )
    except Exception as e:
        print(f"❌ Kolekcia 'real_skills_collection' sa nenašla. Chyba: {e}")
        return

    # 1. Vytiahneme prvý dostupný skill z DB ako základ na porovnanie
    all_data = collection.get(limit=1)
    if not all_data['ids']:
        print("⚠️ Databáza je prázdna. Musíš najprv naimportovať skilly.")
        return

    source_id = all_data['ids'][0]
    source_name = all_data['metadatas'][0]['name']
    source_text = all_data['documents'][0]

    print(f"\n🎯 Porovnávame skill: **{source_name}** (ID: {source_id})")
    print("-" * 60)

    # 2. Hľadáme 11 najbližších (prvý bude on sám)
    results = collection.query(
        query_texts=[source_text],
        n_results=11,
        include=["metadatas", "distances"]
    )

    print(f"{'Rank':<5} | {'Distance':<10} | {'Similarity':<10} | {'Skill Name'}")
    print("-" * 70)

    for i in range(len(results['ids'][0])):
        idx = results['ids'][0][i]
        dist = results['distances'][0][i]
        name = results['metadatas'][0][i]['name']
        sim = 1 - dist # Cosine similarity približne

        if idx == source_id:
            continue # Preskočíme samého seba

        print(f"{i:<5} | {dist:<10.4f} | {sim:<10.4f} | {name}")

if __name__ == "__main__":
    check_closest_skills()