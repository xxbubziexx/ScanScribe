"""Authentication routes."""
import json
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.event import SystemSetting
from ..models.user import User
from ..config import get_settings
from ..utils.limiter import limiter

settings = get_settings()
router = APIRouter(prefix="/api/auth", tags=["authentication"])

# Password hashing
# Passlib 1.7.4 + bcrypt 4.0+ compatibility fix
import passlib.handlers.bcrypt
try:
    passlib.handlers.bcrypt._BcryptBackend._finalize_backend_mixin = classmethod(lambda cls, name, dryrun: True)
except Exception:
    pass

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


from ..schemas.user import UserCreate, UserResponse, Token, TokenData


# Utility functions
def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hash a password."""
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, settings.secret_key, algorithm=settings.algorithm)
    return encoded_jwt


def get_user_by_username(db: Session, username: str) -> Optional[User]:
    """Get user by username."""
    return db.query(User).filter(User.username == username).first()


def get_user_by_email(db: Session, email: str) -> Optional[User]:
    """Get user by email."""
    return db.query(User).filter(User.email == email).first()


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
) -> User:
    """Get current authenticated user from JWT token."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
        token_data = TokenData(username=username)
    except JWTError:
        raise credentials_exception
    
    user = get_user_by_username(db, username=token_data.username)
    if user is None:
        raise credentials_exception

    # Update last_seen_at (throttled to at most once per 60 seconds)
    now = datetime.now(timezone.utc)
    last = user.last_seen_at
    if last is None or (now - (last if last.tzinfo else last.replace(tzinfo=timezone.utc))).total_seconds() > 60:
        user.last_seen_at = now
        try:
            db.commit()
        except Exception:
            db.rollback()

    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user)
) -> User:
    """Ensure current user is active."""
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


async def get_current_admin_user(
    current_user: User = Depends(get_current_active_user)
) -> User:
    """Ensure current user is an active admin."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


# Routes
MIN_PASSWORD_LENGTH = 8


class RegistrationStatusResponse(BaseModel):
    """Public registration and initial station claim status."""
    claimed: bool
    allow_public_registration: bool
    can_register: bool
    min_password_length: int


def _allow_public_registration() -> bool:
    cfg = getattr(get_settings().config, "auth", None)
    return bool(getattr(cfg, "allow_public_registration", False))


@router.get("/registration-status", response_model=RegistrationStatusResponse)
def registration_status(db: Session = Depends(get_db)):
    """Return whether the install has been claimed and whether /register is open."""
    user_count = db.query(User).count()
    claimed = user_count > 0
    allow_public = _allow_public_registration()
    return RegistrationStatusResponse(
        claimed=claimed,
        allow_public_registration=allow_public,
        can_register=(not claimed) or allow_public,
        min_password_length=MIN_PASSWORD_LENGTH,
    )


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_data: UserCreate, db: Session = Depends(get_db)):
    """Register a new user.

    The first account created in an empty database is granted administrator rights.
    Once claimed, public registration is closed unless auth.allow_public_registration
    is enabled in config.yml.
    """
    existing_count = db.query(User).count()
    if existing_count > 0 and not _allow_public_registration():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is disabled. Ask an administrator to create your account.",
        )

    if len(user_data.password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters",
        )

    # Check if username exists
    if get_user_by_username(db, user_data.username):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username already registered"
        )
    
    # Check if email exists
    if get_user_by_email(db, user_data.email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    hashed_password = get_password_hash(user_data.password)
    is_first_user = existing_count == 0

    db_user = User(
        username=user_data.username,
        email=user_data.email,
        hashed_password=hashed_password,
        is_active=True,
        is_admin=is_first_user,
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add(db_user)
    if is_first_user:
        existing_onboarding = (
            db.query(SystemSetting)
            .filter(SystemSetting.key == "onboarding_completed")
            .first()
        )
        if not existing_onboarding:
            db.add(
                SystemSetting(
                    key="onboarding_completed",
                    value=json.dumps({"completed": False}),
                )
            )
    db.commit()
    db.refresh(db_user)
    return db_user


@router.post("/login", response_model=Token)
@router.post("/token", response_model=Token)
@limiter.limit("5/minute")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """Login and get access token."""
    user = get_user_by_username(db, form_data.username)
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inactive user"
        )
    
    user.last_seen_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except Exception:
        db.rollback()

    access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
    access_token = create_access_token(
        data={"sub": user.username}, expires_delta=access_token_expires
    )
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_active_user)):
    """Get current user information."""
    return current_user
