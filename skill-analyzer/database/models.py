from sqlalchemy import Column, Integer, String, ForeignKey, Float, JSON
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()

class Skill(Base):
    """Primary table for raw and normalized skill registry"""
    __tablename__ = 'skills'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    standardized_name = Column(String)
    esco_skill_id = Column(Integer, ForeignKey('esco_skills.id'), nullable=True)
    frequency = Column(Integer, default=0)
    status = Column(Integer, default=0)

    esco_skill = relationship("EscoSkill", back_populates="skills")

class EscoSkill(Base):
    """ESCO mapping layer"""
    __tablename__ = 'esco_skills'

    id = Column(Integer, primary_key=True)
    esco_skill_name = Column(String, nullable=False)
    definition = Column(String)
    frequency = Column(Integer, default=0)
    status = Column(Integer, default=0)
    real_skill_id = Column(Integer, ForeignKey('real_skills.id'), nullable=True)

    skills = relationship("Skill", back_populates="esco_skill")
    real_skill = relationship("RealSkill", back_populates="esco_skills")

class RealSkill(Base):
    """Core canonical skill space"""
    __tablename__ = 'real_skills'

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    definition = Column(String)
    frequency = Column(Integer, default=0)
    status = Column(Integer, default=0)

    # RELÁCIE
    esco_skills = relationship("EscoSkill", back_populates="real_skill")
    metadata_records = relationship("MetaRealSkill", back_populates="real_skill")
    
    # OPRAVA: Špecifikujeme, že similarities sa viažu na skill_a_id
    similarities = relationship(
        "SimilarityMatrix", 
        foreign_keys="[SimilarityMatrix.skill_a_id]", 
        back_populates="skill_a"
    )

class MetaRealSkill(Base):
    """Feature enrichment layer"""
    __tablename__ = 'meta_real_skills'

    id = Column(Integer, primary_key=True)
    real_skill_id = Column(Integer, ForeignKey('real_skills.id'), nullable=False)
    metadata_json = Column(JSON, nullable=True)  # Renamed from 'metadata' to avoid keyword conflict
    status = Column(Integer, default=0)

    real_skill = relationship("RealSkill", back_populates="metadata_records")

class SimilarityMatrix(Base):
    """Pairwise similarity graph - flat structure"""
    __tablename__ = 'similarity_matrix'

    id = Column(Integer, primary_key=True)
    
    # Cudzie kľúče
    skill_a_id = Column(Integer, ForeignKey('real_skills.id', ondelete="CASCADE"), nullable=False)
    skill_b_id = Column(Integer, ForeignKey('real_skills.id', ondelete="CASCADE"), nullable=False)
    
    similarity = Column(Float, nullable=False)

    # RELÁCIE: Tu musíme tiež pridať back_populates a specifikovať kľúče
    skill_a = relationship(
        "RealSkill", 
        foreign_keys=[skill_a_id], 
        back_populates="similarities"
    )
    
    # Pre skill_b stačí jednoduchá relácia bez back_populates (pokiaľ nechceš obojsmerný link)
    skill_b = relationship("RealSkill", foreign_keys=[skill_b_id])

