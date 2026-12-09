"""Rebuild out/data.pkl from the raw files of the 4 September 2026 session (added for the repository).
data.pkl holds S (phone and arm on the host clock, from pipeline.load_session) and tq, Q (reference, from
pipeline.load_reference). The other September scripts start from this file."""
import os, pickle
import pipeline as P

HERE = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
S = P.load_session()
tq, Q = P.load_reference()
pickle.dump({"S": S, "tq": tq, "Q": Q}, open(os.path.join(HERE, "out", "data.pkl"), "wb"))
print("out/data.pkl:", S["n_phone"], "phone samples,", S["n_arm"], "arm samples,", len(tq), "reference samples")
