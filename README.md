# Finanzas personales

Una app personal para ver mis ingresos y gastos desde el móvil, ordenados por categorías.
Puede usar datos de ejemplo, un banco simulado o una cuenta real de Kutxabank.

## Empezar

Necesita Python 3.11 o posterior.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m finances
```

En Windows, usa `.venv\Scripts\` en lugar de `.venv/bin/`.

Abre http://localhost:8000, ve a **Cargar** y pulsa **Cargar datos de ejemplo**. Después abre **Resumen**.

Para probarla con datos ficticios desde un móvil en la misma wifi, iníciala con `--phone`. Muestra la dirección y una contraseña.
Para datos reales, mira [Usarla desde el móvil](#usarla-desde-el-móvil).

## Cargar un archivo

- **CSV** con las columnas `date,description,amount,currency,account,reference`.
  Las fechas son como `2026-01-31` y los importes como `-12.30`, negativos si has pagado. `reference` puede ir vacía.
  Para ver un ejemplo, ejecuta `.venv/bin/python -m finances.sample`.
- **JSON** con el formato de los
  [datos de ejemplo de Enable Banking](https://enablebanking.com/docs/api/sandbox/).

Solo se admiten euros. Si un archivo tiene algún error, se rechaza entero.

Con un banco conectado no se pueden cargar archivos CSV ni el ejemplo: el mismo movimiento contaría dos veces.

## Empezar con una base de datos vacía

Hazlo antes de conectar un banco si has cargado archivos o el ejemplo. Cierra la app e iníciala con otro archivo:

```bash
FINANCES_DB=data/bank.db .venv/bin/python -m finances
```

Desde entonces, usa siempre ese comando. Tus datos anteriores se quedan en `data/finances.db`, y vuelven a abrirse si la
inicias sin `FINANCES_DB`.

## Probarla con un banco simulado

Hazlo antes de conectar el tuyo.

1. Regístrate en [enablebanking.com](https://enablebanking.com/sign-in/) y abre
   [API applications](https://enablebanking.com/cp/applications).
2. Añade una aplicación. Deja **Sandbox** y la opción de generar la clave en el navegador. Como dirección de vuelta (redirect URL), usa:
   `http://localhost:8000/bank/callback`
3. El navegador descarga la clave, un archivo con un nombre como `aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.pem`. No le cambies el
   nombre ni la compartas nunca. En un Mac, sácala de Descargas y haz que solo tú puedas leerla:

   ```bash
   mkdir -p ~/.finances && mv ~/Downloads/*-*-*-*-*.pem ~/.finances/ && chmod 600 ~/.finances/*.pem
   ```
4. En el panel de control, añade algunos movimientos en euros al
   [Mock ASPSP](https://enablebanking.com/docs/api/sandbox/), el banco simulado.
5. Inicia la app con una [base de datos vacía](#empezar-con-una-base-de-datos-vacía), abre **Banco**,
   pulsa **Conectar un banco** y elige **Mock ASPSP**.
6. Pulsa **Actualizar movimientos**. La primera vez trae el historial. Los que lleguen después aparecen en **Resumen** como
   «movimientos nuevos por clasificar»: añade uno en el Mock ASPSP y vuelve a pulsar el botón para verlo.

## Conectar tu banco real

Solo se permite Kutxabank. Tus movimientos se quedan en este ordenador.

1. Lee [docs/SECURITY.md](docs/SECURITY.md) y activa el cifrado del disco: FileVault en un Mac.
2. En [API applications](https://enablebanking.com/cp/applications), añade una aplicación y elige **Production**. Usa la misma
   dirección de vuelta que antes. Si tiene que empezar por `https`, prepara primero [el móvil](#usarla-desde-el-móvil) y usa
   `https://<nombre que muestra --private>/bank/callback`.
3. Pide una descripción, un correo de contacto y enlaces a una política de privacidad y unas condiciones de uso. Enable Banking dice que
   [no los comprueba](https://enablebanking.com/docs/faq/) si la aplicación se activa enlazando tus propias cuentas.
4. Pulsa **Activate by linking accounts** y enlaza cada cuenta que quieras ver.
5. Guarda la clave nueva separada de la del banco simulado. Cambia el nombre por el de tu archivo:

   ```bash
   mkdir -p ~/.finances/real && mv ~/Downloads/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee.pem ~/.finances/real/ && chmod 600 ~/.finances/real/*.pem
   ```
6. Inicia la app con esa clave y una base de datos nueva, y usa siempre este comando desde entonces:

   ```bash
   FINANCES_KEY="$(ls ~/.finances/real/*.pem)" FINANCES_DB=data/kutxabank.db .venv/bin/python -m finances
   ```
7. Abre **Banco**, pulsa **Conectar un banco**, elige **Kutxabank** y apruébalo en la app de Kutxabank. Ábrela tú:
   el navegador no lo hace. Si la última página no se puede abrir, copia su dirección y pégala en la app.
8. El historial se carga en el minuto siguiente, o al pulsar **Actualizar movimientos**. Hazlo en la primera hora: después, muchos bancos
   solo dan 90 días.

Mientras la app está abierta, pregunta al banco cada 6 horas. El acceso dura hasta 180 días; el resumen avisa de cuándo renovarlo.

## Usarla desde el móvil

[Tailscale](https://tailscale.com/download) conecta tus dispositivos entre sí de forma privada y cifrada.

1. Instálalo en este ordenador y en el móvil, e inicia sesión con la misma cuenta en los dos.
2. Inicia la app como siempre, añadiendo `--private`. Muestra la dirección para el móvil.
3. La primera vez, con la app abierta, ejecuta esto en otra terminal. Si te pide activar HTTPS, sigue su enlace:

   ```bash
   tailscale serve --bg 8000
   ```

No uses nunca `tailscale funnel`: abre una dirección a internet. La app rechaza esas visitas.

## Volver a una copia

La app guarda una copia al día de los últimos 14 días que se usó, en una carpeta `backups` junto a la base de datos.
Guarda otra, `before-update`, cada vez que una versión nueva cambia sus tablas, y otra, `before-start-again`, cuando pulsas
**Empezar de cero**. Cierra la app, guarda el archivo actual con otro nombre y pon la copia en su lugar. Por ejemplo:

```bash
mv data/kutxabank.db data/kutxabank-before.db && cp data/backups/kutxabank-2027-01-15.db data/kutxabank.db
```

## Más

Estos documentos son para el desarrollo y están en inglés:

- [docs/PRODUCT.md](docs/PRODUCT.md): qué hace la app y por qué
- [docs/SECURITY.md](docs/SECURITY.md): normas para los datos y las claves
- [Diseño](docs/superpowers/specs/2026-12-27-first-version-design.md): decisiones de la primera versión
