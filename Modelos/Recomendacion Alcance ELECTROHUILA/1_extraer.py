import pandas as pd, comun as C
raw = C.leer(C.conectar()); raw.to_pickle("datos/raw.pkl"); print(len(raw), "órdenes")
