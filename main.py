# main.py
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
import random

from fastapi import FastAPI, Depends, HTTPException, status, Header
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import Column, Integer, String, Boolean, DateTime, JSON, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship, Session
from sqlalchemy import create_engine
from passlib.context import CryptContext
from jose import JWTError, jwt

# --- CONFIG ---
SECRET_KEY = "CHANGE_THIS_TO_A_RANDOM_SECRET"  # <- change in production
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours

DATABASE_URL = "sqlite:///./quiz.db"  # file sqlite for demo

# --- DB SETUP ---
Base = declarative_base()
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# --- PASSWORD HASHING ---
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# --- MODELS ---
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    results = relationship("QuizResult", back_populates="user")


class Question(Base):
    __tablename__ = "questions"
    id = Column(Integer, primary_key=True, index=True)
    text = Column(String, nullable=False)
    options = Column(JSON, nullable=False)  # list of options
    correct_answer = Column(String, nullable=False)  # store value (or index as string)
    created_at = Column(DateTime, default=datetime.utcnow)


class QuizResult(Base):
    __tablename__ = "quiz_results"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    score = Column(Integer, nullable=False)
    total = Column(Integer, nullable=False)
    details = Column(JSON, nullable=False)  # per-question details: {question_id, correct_answer, user_answer, correct_bool}
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="results")


# Create DB tables
Base.metadata.create_all(bind=engine)

# --- SCHEMAS ---
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6)


class TokenOut(BaseModel):
    accessToken: str


class TokenData(BaseModel):
    user_id: Optional[int] = None
    email: Optional[str] = None


class UserOut(BaseModel):
    id: int
    email: EmailStr
    is_admin: bool

    class Config:
        orm_mode = True


class QuestionCreate(BaseModel):
    text: str
    options: List[str]
    correct_answer: str  # must be exactly one of options


class QuestionUpdate(BaseModel):
    text: Optional[str]
    options: Optional[List[str]]
    correct_answer: Optional[str]


class QuestionOut(BaseModel):
    id: int
    text: str
    options: List[str]

    class Config:
        orm_mode = True


class QuizQuestionForUser(BaseModel):
    id: int
    text: str
    options: List[str]

    class Config:
        orm_mode = True


class AnswerItem(BaseModel):
    question_id: int
    answer: str


class QuizResultIn(BaseModel):
    answers: List[AnswerItem]


class QuizResultOut(BaseModel):
    score: int
    total: int
    correct_answers: Dict[int, str]  # question_id -> correct_answer
    details: List[Dict[str, Any]]


# --- AUTH HELPERS ---
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def verify_password(plain_password, hashed_password) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password) -> str:
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def get_user_by_email(db: Session, email: str) -> Optional[User]:
    return db.query(User).filter(User.email == email).first()

def get_user(db: Session, user_id: int) -> Optional[User]:
    return db.query(User).filter(User.id == user_id).first()

# dependency
def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: int = payload.get("sub")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    user = get_user(db, user_id=user_id)
    if user is None:
        raise credentials_exception
    return user

def admin_required(current_user: User = Depends(get_current_user)):
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return current_user

# --- APP ---
app = FastAPI(title="Quiz API (FastAPI + SQLAlchemy + JWT)")

# --- STARTUP: create a default admin if none exists (for convenience) ---
@app.on_event("startup")
def create_default_admin():
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.is_admin == True).first()
        if not admin:
            # create default admin with email admin@example.com / password adminpass (change!)
            if not get_user_by_email(db, "admin@example.com"):
                u = User(
                    email="admin@example.com",
                    hashed_password=get_password_hash("adminpass"),
                    is_admin=True
                )
                db.add(u)
                db.commit()
    finally:
        db.close()

# --- AUTH ROUTES ---
@app.post("/register", response_model=UserOut, status_code=201)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    existing = get_user_by_email(db, payload.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=payload.email,
        hashed_password=get_password_hash(payload.password),
        is_admin=False,
    )
    db.add(user)
    db.commit()
    db.refresh(user)2x
    return user

@app.post("/login", response_model=TokenOut)
def login(form_data: RegisterIn, db: Session = Depends(get_db)):
    # Using same schema for simplicity: accept email + password in body
    user = get_user_by_email(db, form_data.email)
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    token = create_access_token(data={"sub": user.id, "email": user.email}, expires_delta=access_token_expires)
    return {"accessToken": token}

# --- ADMIN: CRUD Questions ---
@app.post("/questions", response_model=QuestionOut, status_code=201, dependencies=[Depends(admin_required)])
def create_question(q: QuestionCreate, db: Session = Depends(get_db)):
    if q.correct_answer not in q.options:
        raise HTTPException(status_code=400, detail="correct_answer must be one of options")
    question = Question(text=q.text, options=q.options, correct_answer=q.correct_answer)
    db.add(question)
    db.commit()
    db.refresh(question)
    return question

@app.get("/questions", response_model=List[QuestionOut], dependencies=[Depends(admin_required)])
def list_questions(db: Session = Depends(get_db)):
    qs = db.query(Question).all()
    return qs

@app.get("/questions/{question_id}", response_model=QuestionOut, dependencies=[Depends(admin_required)])
def get_question(question_id: int, db: Session = Depends(get_db)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    return q

@app.put("/questions/{question_id}", response_model=QuestionOut, dependencies=[Depends(admin_required)])
def update_question(question_id: int, payload: QuestionUpdate, db: Session = Depends(get_db)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    if payload.text is not None:
        q.text = payload.text
    if payload.options is not None:
        q.options = payload.options
    if payload.correct_answer is not None:
        if payload.options and payload.correct_answer not in payload.options:
            raise HTTPException(status_code=400, detail="correct_answer must be one of options")
        # if options not provided, ensure correct_answer in existing options
        if not payload.options and payload.correct_answer not in q.options:
            raise HTTPException(status_code=400, detail="correct_answer must be one of existing options")
        q.correct_answer = payload.correct_answer
    db.commit()
    db.refresh(q)
    return q

@app.delete("/questions/{question_id}", status_code=204, dependencies=[Depends(admin_required)])
def delete_question(question_id: int, db: Session = Depends(get_db)):
    q = db.query(Question).filter(Question.id == question_id).first()
    if not q:
        raise HTTPException(status_code=404, detail="Question not found")
    db.delete(q)
    db.commit()
    return

# --- QUIZ: get 2 random questions (without correct answer) ---
@app.get("/quiz", response_model=List[QuizQuestionForUser])
def get_quiz(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    qs = db.query(Question).all()
    if not qs:
        return []
    # choose up to 2 random distinct
    chosen = random.sample(qs, k=min(2, len(qs)))
    result = []
    for q in chosen:
        result.append(QuizQuestionForUser.from_orm(q))
    return result

# --- QUIZ: submit results ---
@app.post("/quiz/result", response_model=QuizResultOut)
def submit_quiz_result(payload: QuizResultIn, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not payload.answers:
        raise HTTPException(status_code=400, detail="No answers submitted")

    question_ids = [a.question_id for a in payload.answers]
    # fetch questions
    questions = db.query(Question).filter(Question.id.in_(question_ids)).all()
    q_map = {q.id: q for q in questions}

    details = []
    score = 0
    total = len(payload.answers)

    for ans in payload.answers:
        q = q_map.get(ans.question_id)
        if not q:
            # treat as incorrect / or raise error? We'll mark incorrect and continue
            details.append({
                "question_id": ans.question_id,
                "correct_answer": None,
                "user_answer": ans.answer,
                "correct": False,
                "note": "question not found"
            })
            continue
        is_correct = (str(ans.answer) == str(q.correct_answer))
        if is_correct:
            score += 1
        details.append({
            "question_id": q.id,
            "correct_answer": q.correct_answer,
            "user_answer": ans.answer,
            "correct": is_correct
        })

    # save result in DB
    result = QuizResult(
        user_id=current_user.id,
        score=score,
        total=total,
        details=details
    )
    db.add(result)
    db.commit()
    db.refresh(result)

    correct_answers = {d["question_id"]: d["correct_answer"] for d in details if d.get("correct_answer") is not None}

    return QuizResultOut(score=score, total=total, correct_answers=correct_answers, details=details)

# --- utility endpoints (optional): get user's results ---
@app.get("/me/results", dependencies=[Depends(get_current_user)])
def my_results(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    results = db.query(QuizResult).filter(QuizResult.user_id == current_user.id).order_by(QuizResult.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "score": r.score,
            "total": r.total,
            "details": r.details,
            "created_at": r.created_at,
        } for r in results
    ]
