from src.core.pipeline import Pipeline
from database.db_setup import DatabaseSetup

def main():
    """
    Main entry point of the application.
    """
    # 1. Spusti setup databáz (PostgreSQL + ChromaDB)
    # Toto vytvorí tabuľky predtým, než do nich začneš sypať dáta
    db_installer = DatabaseSetup()
    db_installer.setup_all()
    
    # 2. Initialize the pipeline
    pipe = Pipeline()
    
    # 3. Run all stages in the defined order
    pipe.run_all()

if __name__ == "__main__":
    main()