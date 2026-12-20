import os
os.environ.update(USE_FIRESTORE="false", SQLITE_DB_PATH=":memory:", DEMO_ACCESS_KEY="local-test-only-key-not-secret")
from fastapi.testclient import TestClient
from main import app

with TestClient(app) as client:
    key = {"X-Demo-Key": os.environ["DEMO_ACCESS_KEY"]}
    assert client.get("/health").status_code == 200
    assert client.get("/api/demo/bootstrap").status_code == 401
    data=client.get("/api/demo/bootstrap", headers=key).json()
    assert (len(data["skus"]),len(data["pharmacies"]),len(data["inventory"])) == (50,10,500)
    def role(r):
        response=client.post("/api/auth/demo-login", headers=key, json={"role":r})
        response.raise_for_status()
        return {**key, "X-Demo-Session":response.json()["token"]}
    customer,seller,auditor=map(role,["customer","seller","auditor"])
    path="/api/seller/ph-1/inventory/napa-500"
    assert client.patch(path,headers=customer,json={"status":"Confirmed In Stock"}).status_code==403
    assert client.patch(path,headers=seller,json={"status":"Confirmed In Stock"}).status_code==200
    assert client.get("/api/medicines/search",headers=key,params={"q":"napa-500"}).json()["sku"]["id"]=="napa-500"
    assert client.post("/api/reservations",headers=customer,json={"pharmacy_id":"fake","sku_id":"fake"}).status_code==404
    res=client.post("/api/reservations",headers=customer,json={"pharmacy_id":"ph-1","sku_id":"napa-500"}).json()
    assert res["pickup_code"] is None
    seller_path="/api/seller/reservations/"+res["id"]
    assert client.patch(seller_path,headers=seller,json={"action":"confirm"}).json()["pickup_code"] is None
    pickup=client.get("/api/reservations/"+res["id"],headers=customer).json()["pickup_code"]
    assert client.patch(seller_path,headers=seller,json={"action":"complete","pickup_code":"invalid"}).status_code==400
    assert client.patch(seller_path,headers=seller,json={"action":"complete","pickup_code":pickup}).json()["status"]=="Completed"
    assert client.post("/api/medicine-requests",headers=customer,json={"medicine_name":"Napa 500 mg Tablet"}).status_code==200
    assert client.get("/api/seller/ph-1/restock-alerts",headers=seller).status_code==200
    assert client.get("/api/auditor/dispute-queue",headers=customer).status_code==403
    assert client.get("/api/auditor/dispute-queue",headers=auditor).status_code==200
    assert client.post("/api/ai/chat",headers=key,json={"message":"Where can I find Napa 500?"}).status_code==200
    assert client.post("/api/admin/seed",headers=key).status_code==404
print("Local smoke tests passed.")
