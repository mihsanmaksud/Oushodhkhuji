"""Local tests for opt-in AI, no live Gemini credentials or Firestore."""
import os
os.environ.update(USE_FIRESTORE="false", SQLITE_DB_PATH=":memory:", DEMO_ACCESS_KEY="local-test-only-key-not-secret")
os.environ.pop("GEMINI_API_KEY",None)
from types import SimpleNamespace
from fastapi.testclient import TestClient
import main

with TestClient(main.app) as client:
    key={"X-Demo-Key":os.environ["DEMO_ACCESS_KEY"]}
    def role(r):
        response=client.post("/api/auth/demo-login",headers=key,json={"role":r})
        response.raise_for_status()
        return {**key,"X-Demo-Session":response.json()["token"]}
    seller=role("seller")
    customer=role("customer")
    def help_question(message,smart=False,lang="en"):
        response=client.post("/api/ai/help",headers=key,json={"message":message,"smart_help":smart,"lang":lang})
        response.raise_for_status()
        return response.json()
    assert client.post("/api/ai/help",json={"message":"hello"}).status_code==401
    assert help_question("How do I reserve?")["topic"]=="reservation"
    assert help_question("How do I request stock?")["topic"]=="request"
    assert help_question("How does the pickup code work?")["topic"]=="pickup"
    assert help_question("ভয়েস সার্চ কীভাবে করব?",lang="bn")["topic"]=="voice"
    assert help_question("Which medicine should I take for fever?",smart=True)["source"]=="safety"
    assert help_question("I am looking for a general conversation")["source"]=="local_help"
    path="/api/seller/ph-2/ai-insights"
    assert client.post(path,headers=customer).status_code==403
    assert client.post("/api/seller/fake/ai-insights",headers=seller).status_code==404
    d=client.post(path,headers=seller).json()
    assert d["source"]=="local_fallback" and len(d["insights"])>=3
    # Mock Gemini only to test routing, caching, and private data minimization.
    calls=[]
    def mock_reply(**kw):
        calls.append(kw["contents"])
        return SimpleNamespace(text="pickup" if "Options and keyword" in kw["contents"] else "frequency")
    main.genai=SimpleNamespace(Client=lambda **kw:SimpleNamespace(models=SimpleNamespace(generate_content=mock_reply)))
    os.environ["GEMINI_API_KEY"]="test-only-not-real"
    assert help_question("How do I reserve?",smart=True)["source"]=="local_help"
    assert client.get("/api/medicines/search",headers=key,params={"q":"napa-500"}).status_code==200
    assert not calls
    a=help_question("reservation pickup private-text-123",smart=True)
    assert a["source"]=="gemini" and a["topic"]=="pickup",a
    assert "private-text-123" not in calls[0]
    a=help_question("reservation pickup",smart=True)
    assert a["source"]=="gemini_cached" and len(calls)==1
    x=client.post(path,headers=seller).json()
    assert x["source"]=="gemini" and x["insights"][0]["title"]=="Strongest demand signal"
    assert len(calls)==2
    y=client.post(path,headers=seller).json()
    assert y["source"]=="gemini_cached" and len(calls)==2
print("AI assistance tests passed.")
