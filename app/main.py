# Patch hashlib for ripemd160 support before importing bitsv
import hashlib
from Crypto.Hash import RIPEMD160

def _ripemd160_new(data=b''):
    h = RIPEMD160.new()
    h.update(data)
    return h

# Monkey-patch hashlib.new to support ripemd160
_original_hashlib_new = hashlib.new
def _patched_hashlib_new(name, data=b'', **kwargs):
    if name.lower() == 'ripemd160':
        return _ripemd160_new(data)
    return _original_hashlib_new(name, data, **kwargs)

hashlib.new = _patched_hashlib_new

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from bitsv import Key
import requests

app = FastAPI()

# Disable CORS. Do not remove this for full-stack development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)

class PayRequest(BaseModel):
    privateKey: str
    toAddress: str
    fee: int
    amount: int

@app.get("/healthz")
async def healthz():
    return {"status": "ok"}

@app.post("/create")
async def create_address():
    """Generate a new BSV address and private key"""
    try:
        key = Key()
        return {
            "success": True,
            "address": key.address,
            "privateKey": key.to_wif()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/pay")
async def pay(request: PayRequest):
    """Send BSV from one address to another"""
    try:
        key = Key(request.privateKey)
        
        # Get UTXOs using bitsv's built-in method
        key.get_unspents()
        
        if not key.unspents:
            raise HTTPException(status_code=400, detail="No UTXOs available for this address")
        
        # Calculate total available balance
        total_balance = key.get_balance()
        required_amount = request.amount + request.fee
        
        if total_balance < required_amount:
            raise HTTPException(
                status_code=400, 
                detail=f"Insufficient balance. Available: {total_balance} satoshis, Required: {required_amount} satoshis"
            )
        
        # Create transaction with specified outputs and fee
        outputs = [(request.toAddress, request.amount, 'satoshi')]
        
        # Create and broadcast transaction
        tx_hex = key.create_transaction(outputs, fee=request.fee, leftover=key.address)
        
        # Broadcast via WhatsOnChain
        broadcast_url = "https://api.whatsonchain.com/v1/bsv/main/tx/raw"
        broadcast_response = requests.post(
            broadcast_url,
            json={"txhex": tx_hex},
            headers={"Content-Type": "application/json"}
        )
        
        if broadcast_response.status_code != 200:
            # Try alternative broadcast via local node
            try:
                import subprocess
                result = subprocess.run(
                    [
                        "/home/ubuntu/bsv-node/bitcoin/bin/bitcoin-cli",
                        "-conf=/home/ubuntu/bsv-node/bitcoin-data/bitcoin.conf",
                        "-datadir=/home/ubuntu/bsv-node/bitcoin-data",
                        "sendrawtransaction",
                        tx_hex
                    ],
                    capture_output=True,
                    text=True
                )
                if result.returncode == 0:
                    txid = result.stdout.strip()
                else:
                    raise HTTPException(
                        status_code=400, 
                        detail=f"Failed to broadcast transaction: {broadcast_response.text}"
                    )
            except Exception:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Failed to broadcast transaction: {broadcast_response.text}"
                )
        else:
            txid = broadcast_response.text.strip().replace('"', '')
        
        return {
            "success": True,
            "txid": txid,
            "amount": request.amount,
            "fee": request.fee,
            "toAddress": request.toAddress
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
