# API Matriz de Alcance: guía de consumo

El servicio devuelve, por cada NIC, un porcentaje de 0 a 100 (`pct_recomendado`) según el proyecto
y la actividad. **No significa lo mismo en cada actividad:**

- `scr`: probabilidad de que la orden salga efectiva con el alcance recomendado.
- `cobros`: probabilidad de que la cuenta pague si se la visita **el día del cálculo**. El día pesa
  (la gente paga cerca de su fecha habitual), así que el % de mañana puede cambiar aunque la cuenta no.

## Datos generales

| Dato | Valor |
| --- | --- |
| URL base | `http://52.88.48.137` |
| Autenticación | Ninguna |
| Formato | JSON (`Content-Type: application/json`) |
| Máximo por petición | 5.000 NICs |
| Tiempo de respuesta | 1 a 2 segundos |
| Documentación interactiva | `http://52.88.48.137/docs` |

| Método | Ruta | Para qué |
| --- | --- | --- |
| POST | `/api/v1/matriz-alcance?proyecto=…&actividad=…` | Varios NICs a la vez |
| GET | `/api/v1/matriz-alcance/{nic}?proyecto=…&actividad=…` | Un solo NIC |

Los porcentajes se actualizan una vez al día, en la madrugada.

## Proyecto y actividad (obligatorios)

Los dos van en la URL, en las dos rutas. Si falta alguno, responde `422`.

| Parámetro | Valores | Notas |
| --- | --- | --- |
| `proyecto` | `aire`, `electrohuila` | Sin importar mayúsculas |
| `actividad` | `scr`, `cobros` | `cobro` vale igual que `cobros` |

Matrices disponibles hoy:

| Proyecto | Actividad | Estado |
| --- | --- | --- |
| `aire` | `scr` | Disponible |
| `electrohuila` | `scr` | Disponible |
| `aire` | `cobros` | Disponible: toda cuenta con alguna gestión de cobro |
| `electrohuila` | `cobros` | No existe todavía: responde `404` |

## POST: varios NICs

`POST /api/v1/matriz-alcance?proyecto=aire&actividad=scr`

Cuerpo de la petición: una lista `nics` de 1 a 5.000 NICs. Se pueden mandar como texto o como
número; los espacios y los repetidos se ignoran.

```json
{
  "nics": ["7913631", "1072118", "123"]
}
```

Respuesta `200`:

```json
{
  "solicitados": 3,
  "encontrados": 2,
  "no_encontrados": ["123"],
  "resultados": [
    {"nic": "7913631", "pct_recomendado": 98.5},
    {"nic": "1072118", "pct_recomendado": null}
  ]
}
```

| Campo | Tipo | Qué es |
| --- | --- | --- |
| `solicitados` | número | NICs distintos que se pidieron |
| `encontrados` | número | NICs que vinieron en `resultados` |
| `no_encontrados` | lista de texto | NICs sin gestiones en ese proyecto y actividad: no tienen porcentaje |
| `resultados` | lista | Un elemento por NIC encontrado, en el mismo orden en que se pidió |
| `resultados[].nic` | texto | El NIC |
| `resultados[].pct_recomendado` | número o `null` | El % de la actividad (ver arriba), con un decimal |

Cuando `pct_recomendado` viene en `null`, el NIC no tiene recomendación. En `scr`, por ejemplo,
porque pagó después de su última suspensión; en `cobros`, porque ya pagó este mes o no tiene balanza.

Con más de 5.000 NICs hay que partir la lista y hacer varias peticiones.

## GET: un NIC

`GET /api/v1/matriz-alcance/{nic}?proyecto=aire&actividad=scr`

El NIC va en la ruta y solo puede tener dígitos.

```
GET http://52.88.48.137/api/v1/matriz-alcance/7913631?proyecto=aire&actividad=scr
```

Respuesta `200`:

```json
{"nic": "7913631", "pct_recomendado": 98.5}
```

Los campos significan lo mismo que en el POST. Si el NIC no tiene gestiones en ese proyecto y
actividad, responde `404` (ver [Errores](#errores)).

## Errores

| Código | Cuándo | Qué hacer |
| --- | --- | --- |
| `400` | `proyecto` o `actividad` con un valor que no existe | Usar uno de los valores de la tabla de arriba; `detail` dice cuáles valen |
| `404` | La matriz de ese proyecto y actividad no existe todavía | Ver «Matrices disponibles»; `detail` las lista |
| `404` | GET de un NIC sin gestiones en ese proyecto y actividad | Nada: ese NIC no tiene porcentaje |
| `422` | Falta `proyecto` o `actividad`, lista vacía, más de 5.000 NICs o un NIC con algo distinto de dígitos | Corregir la petición; `msg` dice cuál es el problema |

En el POST, un NIC sin gestiones no da error: sale en `no_encontrados`.

`404` (matriz que no existe todavía):

```json
{"detail": "Todavía no hay matriz de alcance para electrohuila/cobros. Disponibles: aire/cobros, aire/scr, electrohuila/scr."}
```

`404` (NIC sin gestiones):

```json
{"detail": "El NIC 123 no tiene gestiones de SCR en aire: no hay nada que recomendarle."}
```

`422` (un NIC inválido):

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body", "nics"],
      "msg": "Value error, NIC inválido: '12a'. Debe tener solo dígitos."
    }
  ]
}
```

## Ejemplos

### curl

```bash
# Varios NICs
curl -X POST "http://52.88.48.137/api/v1/matriz-alcance?proyecto=aire&actividad=scr" \
  -H "Content-Type: application/json" \
  -d '{"nics": ["7913631", "1072118", "123"]}'

# Un NIC
curl "http://52.88.48.137/api/v1/matriz-alcance/7913631?proyecto=aire&actividad=scr"
```

### Python

Para listas de más de 5.000 NICs, este ejemplo las parte en bloques.

```python
import requests

URL = "http://52.88.48.137/api/v1/matriz-alcance"

def consultar(nics: list[str], proyecto: str, actividad: str) -> dict[str, float | None]:
    pct: dict[str, float | None] = {}
    params = {"proyecto": proyecto, "actividad": actividad}
    for i in range(0, len(nics), 5000):
        r = requests.post(URL, params=params, json={"nics": nics[i:i + 5000]}, timeout=60)
        r.raise_for_status()
        for fila in r.json()["resultados"]:
            pct[fila["nic"]] = fila["pct_recomendado"]
    return pct

print(consultar(["7913631", "1072118", "123"], "aire", "scr"))
# {'7913631': 98.5, '1072118': None}

# Un NIC
r = requests.get(f"{URL}/7913631", params={"proyecto": "aire", "actividad": "scr"}, timeout=30)
if r.status_code == 404:
    print(r.json()["detail"])
else:
    print(r.json()["pct_recomendado"])
```

### JavaScript

```javascript
const URL = "http://52.88.48.137/api/v1/matriz-alcance";
const params = "proyecto=aire&actividad=scr";

// Varios NICs
const r = await fetch(`${URL}?${params}`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ nics: ["7913631", "1072118", "123"] }),
});
const datos = await r.json();
for (const fila of datos.resultados) {
  console.log(fila.nic, fila.pct_recomendado);
}

// Un NIC
const uno = await fetch(`${URL}/7913631?${params}`);
if (uno.ok) console.log((await uno.json()).pct_recomendado);
```

### PowerShell

```powershell
$url = "http://52.88.48.137/api/v1/matriz-alcance"
$params = "proyecto=aire&actividad=scr"

# Varios NICs
$cuerpo = @{ nics = @("7913631", "1072118", "123") } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -Uri "$url`?$params" -ContentType "application/json" -Body $cuerpo
$r.resultados | Format-Table nic, pct_recomendado

# Un NIC
(Invoke-RestMethod -Uri "$url/7913631?$params").pct_recomendado
```
