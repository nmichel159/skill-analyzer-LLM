import os
import chromadb
from chromadb.utils import embedding_functions
from sqlalchemy import create_engine
from dotenv import load_dotenv

# Import tvojej základnej triedy pre SQLAlchemy modely
# Predpokladám, že cesta k models je správna voči tomuto súboru
from .models import Base 

load_dotenv()

class DatabaseSetup:
    def __init__(self):
        """
        Načíta konfiguračné údaje z .env a pripraví URL pre PostgreSQL.
        """
        user = os.getenv("DB_USER", "myuser")
        password = os.getenv("DB_PASSWORD", "mypassword")
        host = os.getenv("DB_HOST", "localhost")
        port = os.getenv("DB_PORT", "5432")
        db_name = os.getenv("DB_NAME", "skill_db")
        
        # SQLAlchemy URL pre PostgreSQL
        self.db_url = f"postgresql://{user}:{password}@{host}:{port}/{db_name}"
        
        # Cesta pre ChromaDB (v priečinku projektu)
        self.vector_db_path = os.path.join(os.getcwd(), "data", "vector_stores")

    def setup_all(self):
        """Spustí kompletnú inicializáciu SQL aj Vektorovej DB."""
        print("🏗️  Initializing Database Systems...")
        self._setup_postgresql()
        self._setup_chroma()
        print("✅  Database setup complete.")

    def _setup_postgresql(self):
        """Vytvorí tabuľky v PostgreSQL podľa SQLAlchemy modelov."""
        print(f"  - Connecting to PostgreSQL at {os.getenv('DB_HOST')}...")
        try:
            # Vytvorenie engine (iba pre setup stačí základný)
            engine = create_engine(self.db_url)
            
            # Base.metadata.create_all vytvorí tabuľky len ak neexistujú
            Base.metadata.create_all(engine)
            print("  - SQL tables verified/created.")
        except Exception as e:
            print(f"  - ❌ Error during PostgreSQL setup: {e}")
            raise

    def _setup_chroma(self):
        """Pripraví lokálnu ChromaDB pre embeddingy."""
        print(f"  - Initializing ChromaDB at {self.vector_db_path}")
        
        os.makedirs(self.vector_db_path, exist_ok=True)
        
        # PersistentClient pre ukladanie na disk
        client = chromadb.PersistentClient(path=self.vector_db_path)
        
        # Inicializácia embedding funkcie (SentenceTransformer)
        emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="all-MiniLM-L6-v2"
        )
        
        # Vytvorenie kolekcií
        client.get_or_create_collection(name="esco_embedding", embedding_function=emb_fn)
        client.get_or_create_collection(name="real_embedding", embedding_function=emb_fn)
        print("  - ChromaDB collections verified/created.")

    def get_db_url(self):
        """Pomocná metóda na získanie URL pre SQLAlchemy engine v iných častiach kódu."""
        return self.db_url