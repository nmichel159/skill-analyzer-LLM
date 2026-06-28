import os
import importlib.util
import sys
from dotenv import load_dotenv

# Pridanie koreňového adresára do sys.path pre správne importy
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from database.db_setup import DatabaseSetup

load_dotenv()

class Pipeline:
    def __init__(self):
        # Už neriešime lokálnu cestu k súboru, ale berieme URL z .env
        self.db_url = os.getenv("DATABASE_URL")
        
        # Konfigurácia jednotlivých fáz (Stage)
        self.stages_config = {
            "010_frequency_analysis": {
                "limit": 16000,
                "input_file": "candidates_full.csv"  
            },
            "020_load_esco_skills": {
                "batch_size": 10,  
                "num_workers": 1   
            },
            "030_embed_esco_skills": {
                "batch_size": 10,   
                "num_workers": 1   
            },
            "040_load_real_skills": {
                "batch_size": 5,
                "num_workers": 1,
                "k_neighbors":5  
            },
            "050_metadata_real_skills": {
                "batch_size": 5,
                "num_workers": 1,
                "enabled": True
            },
            "060_embed_real_skills": {
                "batch_size": 10,
                "num_workers": 2
            },
            "070_matrix_similarity": {
                "batch_size": 10,    
                "num_workers": 1,     
                "threshold": 0.5     
            }
        }
        

    # 000 Database Initialization Logic
    def run_database_setup(self):
        """Inicializuje PostgreSQL tabuľky a ChromaDB kolekcie, ak ešte nie sú pripravené."""
        print("-" * 60)
        print("Stage [000_database_setup] checking status...")
        
        try:
            from sqlalchemy import inspect
            setup = DatabaseSetup()
            engine = create_engine(setup.get_db_url())
            inspector = inspect(engine)

            # Skontrolujeme, či tabuľka 'skills' už existuje
            if inspector.has_table("skills"):
                print("  - Database tables already exist. Skipping creation.")
            else:
                print("  - Database tables not found. Initializing setup...")
                setup.setup_all()
                print("  - Stage [000_database_setup] completed successfully.")

        except Exception as e:
            # Ak sa nepodarí ani pripojiť (napr. vypnutý Docker), skúsime setup_all, 
            # ktorý vyhodí korektnú chybu o pripojení
            print(f"  - Database check failed or connection error. Attempting full setup...")
            try:
                setup = DatabaseSetup()
                setup.setup_all()
            except Exception as inner_e:
                print(f"Stage [000_database_setup] CRITICAL FAILED: {inner_e}")
                raise inner_e

    # Pomocná metóda na dynamický import a spustenie stage
    def _run_stage_processor(self, stage_name, **kwargs):
        base_dir = os.path.dirname(__file__)
        module_path = os.path.abspath(os.path.join(base_dir, f"../stages/{stage_name}/processor.py"))
        
        if not os.path.exists(module_path):
            raise FileNotFoundError(f"Processor for {stage_name} not found at: {module_path}")

        spec = importlib.util.spec_from_file_location("processor", module_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        
        # Spustí run_processor s dynamickými argumentmi
        return module.run_processor(**kwargs)

    # 010 Frequency Analysis
    def run_010_frequency_analysis_stage(self):
        stage_name = "010_frequency_analysis"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        
        config = self.stages_config[stage_name]
        csv_path = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "../../data/raw", config["input_file"]
        ))
        
        self._run_stage_processor(stage_name, csv_path=csv_path, limit=config["limit"])
        print(f"Stage [{stage_name}] completed.")

    # 020 Load ESCO Skills
    def run_020_load_esco_skills_stage(self):
        stage_name = "020_load_esco_skills"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        
        config = self.stages_config[stage_name]
        self._run_stage_processor(
            stage_name, 
            limit=config["batch_size"], 
            num_workers=config["num_workers"]
        )
        print(f"Stage [{stage_name}] completed.")

    # 030 Embed ESCO Skills
    def run_030_embed_esco_skills_stage(self):
        stage_name = "030_embed_esco_skills"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        
        config = self.stages_config[stage_name]
        self._run_stage_processor(
            stage_name, 
            limit=config["batch_size"], 
            num_workers=config["num_workers"]
        )
        print(f"Stage [{stage_name}] completed.")


    # 040 Load Real Skills
    def run_040_load_real_skills_stage(self):
        stage_name = "040_load_real_skills"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        
        config = self.stages_config[stage_name]
        self._run_stage_processor(
            stage_name, 
            batch_size=config["batch_size"], 
            num_workers=config["num_workers"],
            k_neighbors=config["k_neighbors"]
        )
        print(f"Stage [{stage_name}] completed.")
    
    # 050 Metadata real skills
    def run_050_metadata_real_skills_stage(self):
        stage_name = "050_metadata_real_skills"
        config = self.stages_config[stage_name]
        
        if not config.get("enabled", True):
            print(f"Stage [{stage_name}] is disabled. Skipping.")
            return
        print("-" * 60)
        print(f"Stage [{stage_name}] started")
        
        # Voláme _run_stage_processor, ktorý máš definovaný v Pipeline
        self._run_stage_processor(
            stage_name,
            batch_size=config["batch_size"],
            num_workers=config["num_workers"]
        )

    # 060 Embed Real Skills
    def run_060_embed_real_skills_stage(self):
        stage_name = "060_embed_real_skills"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        config = self.stages_config[stage_name]
       
        # Spustenie procesora
        self._run_stage_processor(
            stage_name, 
            batch_size=config["batch_size"], 
            num_workers=config["num_workers"]
        )
        print(f"Stage [{stage_name}] completed.")



    # 070 Similarity Matrix (All-Pairs Refinement)
    def run_070_similarity_matrix_stage(self):
        stage_name = "070_matrix_similarity"
        print("-" * 60)
        print(f"Stage [{stage_name}] started...")
        config = self.stages_config[stage_name]

    
        # Volanie procesora so striktne 3 parametrami
        self._run_stage_processor(
            stage_name, 
            batch_size=config["batch_size"], 
            num_workers=config["num_workers"],
            threshold=config["threshold"]
        )
        print(f"Stage [{stage_name}] completed.")

    # ==========================================
    # Pipeline Orchestration
    # ==========================================
    def run_all(self):
        """Hlavná metóda na riadenie celej pipeline."""
        print("=" * 60)
        print("🚀 Starting full pipeline execution...")
        print("=" * 60)

        # 0. Vždy skontrolujeme/pripravíme DB (v PostgreSQL create_all neublíži existujúcim dátam)
        self.run_database_setup()

        # 1. Analýza frekvencie
        self.run_010_frequency_analysis_stage()

        # 2. Načítanie ESCO skillov
        self.run_020_load_esco_skills_stage()

        # 3. Refinement (ak ho máš implementovaný)
        self.run_030_embed_esco_skills_stage()

        # 040 Deduplikácia a finálne priradenie
        self.run_040_load_real_skills_stage()
       
        # 050 
        self.run_050_metadata_real_skills_stage()

        # 060 
        self.run_060_embed_real_skills_stage()


        # 070 
        self.run_070_similarity_matrix_stage()

        print("-" * 60)
        print("✅ Pipeline execution completed successfully.")