from sqlalchemy import create_engine, Column, Integer, String, DateTime, Text, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime

DATABASE_URL = "sqlite:///./data/jobs.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class UserConfig(Base):
    __tablename__ = "user_config"
    id = Column(Integer, primary_key=True, index=True)
    country = Column(String)
    role = Column(String)
    keywords = Column(Text)
    cv_filename = Column(String)
    cover_letter = Column(Text)
    salary_min = Column(Integer, default=0)
    modality = Column(String, default="all")  # remote, hybrid, onsite, all
    experience = Column(String, default="any")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class JobOffer(Base):
    __tablename__ = "job_offers"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String)
    company = Column(String)
    location = Column(String)
    url = Column(String, unique=True)
    source = Column(String)  # linkedin, indeed, computrabajo, etc.
    salary = Column(String)
    description = Column(Text)
    status = Column(String, default="new")  # new, applied, rejected, interview, ignored
    found_at = Column(DateTime, default=datetime.utcnow)
    applied_at = Column(DateTime, nullable=True)
    notes = Column(Text, default="")
    match_score = Column(Integer, default=0)


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
