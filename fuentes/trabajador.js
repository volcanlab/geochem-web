"use strict";
/* Web Worker: carga Pyodide y geochem, y atiende los pedidos de la página uno a uno. */
let py = null;
let atender = null;
let excelListo = false;
let versiones = null;
let cola = Promise.resolve();

function avanzar(paso) {
  postMessage({ tipo: "avance", paso });
}

async function iniciar({ config, recursos, motor }) {
  const base = `https://cdn.jsdelivr.net/pyodide/v${config.pyodide}/full/`;
  versiones = config;
  avanzar(0); // Pyodide
  importScripts(`${base}pyodide.js`);
  py = await loadPyodide({ indexURL: base });
  avanzar(1); // pandas y Matplotlib
  const fallos = [];
  await py.loadPackage(["micropip", "numpy", "pandas", "matplotlib"], {
    messageCallback() {},
    errorCallback(texto) { fallos.push(texto); },
  });
  if (fallos.length) throw new Error(fallos.join("; "));
  avanzar(2); // geochem, desde PyPI
  await instalar(`geochem==${config.geochem}`);
  avanzar(3); // desde aquí ya no hay descargas
  py.FS.writeFile("/home/pyodide/motor.py", motor);
  py.globals.set("_recursos_json", JSON.stringify(recursos));
  py.runPython("import motor, json\n_catalogo = motor.configurar(_recursos_json)\ndel _recursos_json");
  atender = py.runPython(
    "lambda accion, datos, bytes_js=None: motor.atender(accion, datos, "
    + "None if bytes_js is None else bytes_js.to_bytes())");
}

async function instalar(requisito) {
  const micropip = py.pyimport("micropip");
  try {
    await micropip.install(requisito);
  } finally {
    micropip.destroy();
  }
}

async function responder({ id, accion, datos, bytes }) {
  if (accion === "iniciar") {
    await iniciar(datos);
    return { id, ok: true, resultado: JSON.parse(py.runPython("json.dumps(_catalogo)")) };
  }
  if (accion === "abrir" && /\.xls[xm]$/i.test(datos.nombre) && !excelListo) {
    await instalar(`openpyxl==${versiones.openpyxl}`);
    excelListo = true;
  }
  const texto = JSON.stringify(datos);
  const salida = bytes ? atender(accion, texto, bytes) : atender(accion, texto);
  if (typeof salida === "string") return { id, ...JSON.parse(salida) };
  const contenido = salida.toJs().slice();
  salida.destroy();
  return { id, ok: true, resultado: contenido };
}

onmessage = ({ data }) => {
  cola = cola.then(async () => {
    try {
      postMessage(await responder(data));
    } catch (error) {
      const original = String((error && error.message) || error);
      postMessage({ id: data.id, ok: false, error: { clave: "e.python", original } });
    }
  });
};
