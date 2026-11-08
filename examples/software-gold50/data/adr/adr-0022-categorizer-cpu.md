# ADR-22: Ejecutar el Categorizer en CPU con float32

Status: Accepted

## Contexto
En MPS el Categorizer devolvía probabilidades distintas en cada ejecución (ver #41). Eso rompía la reproducibilidad del smoke test.

## Decisión
El Categorizer se ejecuta en CPU con float32 y kernels de referencia. Esta decisión afecta al Categorizer. El Gate depende del Categorizer para el control de soporte de cada hecho S1.

## Alternativas
No adoptamos la cuantización a 4 bits. Si la hubiéramos adoptado, el Categorizer dependería del Model gateway.
