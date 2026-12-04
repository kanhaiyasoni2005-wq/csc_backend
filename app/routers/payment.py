from fastapi import APIRouter, Depends, HTTPException
import httpx
from sqlalchemy.orm import Session
from app.models.application import Application
from app.models.order import orders
from app.models.user import user
from app.services.payment import (
    create_cashfree_order,
    fetch_cashfree_payments,
)

from app.core.db import get_db
from app.models.payment import PaymentOrder
from app.schemas.payment import PaymentRequest, PaymentResponse
from app.services.payment import create_cashfree_order
from cashfree_pg.api_client import Cashfree
from helper import is_authenticated
from app.schemas.user import userResponse
from app.schemas.order import applicationSchema
payment_router = APIRouter(prefix="/payment", tags=["Payment"])




@payment_router.post("/create", response_model=PaymentResponse)
async def create_payment(
    data: applicationSchema,
    db: Session = Depends(get_db),
    authuser: userResponse = Depends(is_authenticated),
):
    try:
        user_data = (
            db.query(user)
            .filter(user.id == authuser.id)
            .first()
        )

        if user_data is None:
            raise HTTPException(
                status_code=404,
                detail="User not found",
            )

        order = (
            db.query(orders)
            .filter(orders.user_id == authuser.id)
            .first()
        )

        if order is None:
            order = orders(user_id=authuser.id)
            db.add(order)
            db.flush()

        new_application = Application(
            service_id=data.service_id,
            price=data.price,
            order_id=order.id,
            images=data.images,
            email = user_data.email,
            phone = user_data.phone,
            status = "PENDING"
        )

        db.add(new_application)
        db.flush()

        payment = PaymentOrder(
            customer_id=user_data.id,
            customer_email=str(user_data.email),
            customer_phone=user_data.phone,
            amount=data.price,
            status="PENDING",
        )
        

        db.add(payment)
        db.commit()
        db.refresh(payment)

        result = await create_cashfree_order(payment)

        payment.payment_session_id = result["payment_session_id"]
        

        db.commit()
        db.refresh(payment)

        return payment

    except HTTPException:
        db.rollback()
        raise

    except (ValueError, KeyError) as e:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail="Cashfree order create nahi hua",
        ) from e

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Payment create karte samay error aaya",
        )



@payment_router.post("/verify/{payment_id}")
async def verify_payment(
    payment_id: int,
    db: Session = Depends(get_db),
):
    payment = db.get(PaymentOrder, payment_id)

    if not payment:
        raise HTTPException(404, "Payment not found")

    if not payment.order_id:
        raise HTTPException(400, "Cashfree order ID missing")

    try:
        payments = await fetch_cashfree_payments(payment.order_id)
    except (ValueError, httpx.HTTPError) as e:
        raise HTTPException(
            status_code=502,
            detail="Cashfree se payment status fetch nahi hua",
        ) from e

    for item in payments:
        if item.get("payment_status") == "SUCCESS":
            payment.status = "SUCCESS"
            db.commit()
            db.refresh(payment)

            return {
                "payment_id": payment.id,
                "order_id": payment.order_id,
                "status": payment.status,
                "message": "Payment verified successfully",
            }

    return {
        "payment_id": payment.id,
        "order_id": payment.order_id,
        "status": payment.status,
        "message": "Payment abhi successful nahi hai",
    }