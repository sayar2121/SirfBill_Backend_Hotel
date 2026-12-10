from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel
from uuid import UUID

from models.database import get_db
from models.service_plan import ServicePlan


router = APIRouter(prefix="/api/pricing", tags=["Hotel Pricing"])


class PricingPlanResponse(BaseModel):
    id: UUID
    plan_code: str
    name: str
    description: Optional[str] = None
    price: float
    offer_price: Optional[float] = None
    currency: str = "INR"
    billing_cycle: str = "MONTHLY"
    features: List[str]
    is_active: bool

    class Config:
        from_attributes = True


class DetailedPricingResponse(BaseModel):
    plans: List[PricingPlanResponse]
    categories: List[str]


@router.get("/plans", response_model=List[PricingPlanResponse])
def get_pricing_plans(
    category: Optional[str] = Query(None, description="Filter by category"),
    db: Session = Depends(get_db)
):
    """Get all active pricing plans"""
    query = db.query(ServicePlan).filter(ServicePlan.is_active == True)
    if category:
        query = query.filter(ServicePlan.category == category.upper())
    plans = query.order_by(ServicePlan.category.asc(), ServicePlan.sort_order.asc()).all()
    
    return [
        PricingPlanResponse(
            id=p.id,
            plan_code=p.plan_code,
            name=p.name,
            description=p.description,
            price=float(p.price),
            offer_price=float(p.offer_price) if p.offer_price else None,
            currency=p.currency,
            billing_cycle=p.billing_cycle,
            features=p.features if isinstance(p.features, list) else [],
            is_active=p.is_active
        )
        for p in plans
    ]


@router.get("/detailed", response_model=DetailedPricingResponse)
def get_detailed_pricing(
    category: Optional[str] = Query(None, description="Filter by category"),
    db: Session = Depends(get_db)
):
    """Get detailed pricing with categories"""
    query = db.query(ServicePlan).filter(ServicePlan.is_active == True)
    if category:
        query = query.filter(ServicePlan.category == category.upper())
    plans = query.order_by(ServicePlan.category.asc(), ServicePlan.sort_order.asc()).all()
    
    # Get unique categories
    categories = db.query(ServicePlan.category).filter(ServicePlan.is_active == True).distinct().all()
    category_list = [c[0] for c in categories]
    
    return DetailedPricingResponse(
        plans=[
            PricingPlanResponse(
                id=p.id,
                plan_code=p.plan_code,
                name=p.name,
                description=p.description,
                price=float(p.price),
                offer_price=float(p.offer_price) if p.offer_price else None,
                currency=p.currency,
                billing_cycle=p.billing_cycle,
                features=p.features if isinstance(p.features, list) else [],
                is_active=p.is_active
            )
            for p in plans
        ],
        categories=category_list
    )


@router.get("/plans/{plan_code}", response_model=PricingPlanResponse)
def get_pricing_plan(plan_code: str, db: Session = Depends(get_db)):
    """Get specific pricing plan by code"""
    plan = db.query(ServicePlan).filter(ServicePlan.plan_code == plan_code, ServicePlan.is_active == True).first()
    if not plan:
        raise HTTPException(status_code=404, detail="Pricing plan not found")
    
    return PricingPlanResponse(
        id=plan.id,
        plan_code=plan.plan_code,
        name=plan.name,
        description=plan.description,
        price=float(plan.price),
        offer_price=float(plan.offer_price) if plan.offer_price else None,
        currency=plan.currency,
        billing_cycle=plan.billing_cycle,
        features=plan.features if isinstance(plan.features, list) else [],
        is_active=plan.is_active
    )