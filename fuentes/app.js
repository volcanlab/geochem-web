"use strict";
/* Interfaz. Los nombres y las celdas de la tabla son datos no confiables: solo se
   escriben con textContent y propiedades del DOM, nunca con innerHTML.
   Todos los textos están en textos.en.json y textos.es.json. */
(() => {
const R = JSON.parse(document.getElementById("recursos").textContent);
let C;
const $ = (id) => document.getElementById(id);
const DIAGRAMAS = new Map();
// Map y no un objeto: el usuario puede escribir nombres como «constructor»
const CLASE = new Map();
function cargarCatalogo(catalogo) {
  C = catalogo;
  CLASE.clear();
  for (const d of C.diagramas) DIAGRAMAS.set(d.id, d);
  for (const [clase, nombres] of Object.entries(C.componentes)) {
    for (const nombre of nombres) CLASE.set(nombre, [...(CLASE.get(nombre) || []), clase]);
  }
  pintarTodo();
}
const esDe = (comp, clase) => CLASE.get(comp)?.includes(clase) || false;
const FORMATO = ["title", "tamano", "ms", "marker", "markersize", "legend", "grid"];
const PASOS = ["espacios", "nombres", "numeros", "feot"];
const CLAVE_IDIOMA = "geochem-web.lang";
const MAX_MB = 25;
const COLUMNAS_VISTA = 40;
const PASOS_DE_DESCARGA = 3;
const CANCELADO = "Cancelado";

const S = {
  idioma: "en", puestos: new Map(),
  worker: null, urlWorker: null, paso: 0, listo: null, iniciado: false,
  pendientes: new Map(), siguiente: 1,
  archivo: null, info: null, args: {}, opciones: {},
  pasos: Object.fromEntries(PASOS.map((p) => [p, true])),
  ocupado: false, leyendo: false, exportando: false, lecturas: 0, selecciones: 0,
  urlImagen: null, resultado: null, error: null, firma: "",
};

/* ---------- Idioma ---------- */
/* Escribe un texto con sus datos, igual que texto() en motor.py. */
function t(clave, datos = {}) {
  const mostrar = (valor) => {
    if (Array.isArray(valor)) return valor.map(mostrar).join(", ");
    if (valor && typeof valor === "object") return t(valor.clave, valor.datos);
    return String(valor);
  };
  return R.textos[S.idioma][clave].replace(/\{(\w+)\}/g, (marca, nombre) =>
    (datos && Object.hasOwn(datos, nombre) ? mostrar(datos[nombre]) : marca));
}
const de = (clave, datos) => ({ clave, datos });

/* Texto que cambia con el estado: se recuerda, para traducirlo al cambiar de idioma. */
function poner(id, clave, datos) {
  S.puestos.set(id, clave ? de(clave, datos) : null);
  $(id).textContent = clave ? t(clave, datos) : "";
}

function traducirFijos() {
  document.documentElement.lang = S.idioma;
  for (const nodo of document.querySelectorAll("[data-t]")) nodo.textContent = t(nodo.dataset.t);
  for (const nodo of document.querySelectorAll("[data-t-aria]")) nodo.setAttribute("aria-label", t(nodo.dataset.tAria));
  $("idioma").lang = S.idioma === "en" ? "es" : "en";
  for (const [id, puesto] of S.puestos) if (puesto) $(id).textContent = t(puesto.clave, puesto.datos);
}

function cambiarIdioma() {
  S.idioma = S.idioma === "en" ? "es" : "en";
  try {
    localStorage.setItem(CLAVE_IDIOMA, S.idioma);
  } catch { /* sin almacenamiento, la elección dura lo que dura la página */ }
  traducirFijos();
  if (S.info) pintarLectura();
  pintarGrupos();
  pintarTodo();
  if (S.resultado) pintarResultado();
  if (S.error) mostrarError(S.error);
}

/* ---------- DOM ---------- */
function h(etiqueta, props = {}, ...hijos) {
  const nodo = document.createElement(etiqueta);
  for (const [clave, valor] of Object.entries(props)) {
    if (valor === undefined) continue;
    if (clave.startsWith("on")) nodo.addEventListener(clave.slice(2), valor);
    else if (clave === "clase") nodo.className = valor;
    else if (clave.startsWith("aria-") || clave === "for") nodo.setAttribute(clave, valor);
    else nodo[clave] = valor;
  }
  nodo.append(...hijos.filter((x) => x !== null && x !== undefined));
  return nodo;
}

const opcionDom = (valor, texto, elegida = false) =>
  h("option", { value: valor, textContent: texto, selected: elegida });
const numero = (x) => x.toLocaleString(S.idioma === "es" ? "es-CL" : "en-US", { maximumSignificantDigits: 4 });
const nota = (texto) => h("p", { clase: "nota", textContent: texto });

/* ---------- Motor (Web Worker) ---------- */
function crearTrabajador() {
  // Desde un Blob, para que funcione también al abrir el archivo con doble clic
  S.urlWorker = URL.createObjectURL(new Blob([R.trabajador], { type: "text/javascript" }));
  const worker = new Worker(S.urlWorker);
  worker.onmessage = ({ data }) => {
    if (worker !== S.worker) return;
    liberarUrlWorker();
    if (data.tipo === "avance") {
      S.paso = data.paso;
      $("motor-avance").value = data.paso + 1;
      poner("motor-texto", `u.paso.${data.paso}`, { version: R.config.geochem });
      return;
    }
    const pendiente = S.pendientes.get(data.id);
    S.pendientes.delete(data.id);
    if (!pendiente) return;
    if (data.ok) pendiente.resolver(data.resultado);
    else pendiente.rechazar(data.error);
  };
  worker.onerror = (evento) => {
    evento.preventDefault();
    if (worker !== S.worker) return;
    const original = evento.message || "";
    const estabaListo = S.iniciado;
    rechazarTodo({ clave: "e.python", original, inicio: !estabaListo });
    // Un error del worker fuera de un pedido deja a Python en un estado desconocido
    if (estabaListo) motorDetenido("u.detenido", { detalle: original || de("u.sin_detalle") });
  };
  return worker;
}

function liberarUrlWorker() {
  if (S.urlWorker) URL.revokeObjectURL(S.urlWorker);
  S.urlWorker = null;
}

function rechazarTodo(error) {
  const pendientes = [...S.pendientes.values()];
  S.pendientes.clear();
  for (const { rechazar } of pendientes) rechazar(error);
}

function pedir(accion, datos, bytes) {
  return new Promise((resolver, rechazar) => {
    const id = S.siguiente++;
    S.pendientes.set(id, { resolver, rechazar });
    S.worker.postMessage({ id, accion, datos, bytes });
  });
}

function motorDetenido(clave, datos) {
  if (S.worker) S.worker.terminate();
  S.worker = null;
  liberarUrlWorker();
  S.iniciado = false;
  $("motor").classList.add("falla");
  $("motor-avance").hidden = true;
  $("motor-reintentar").hidden = false;
  poner("motor-texto", clave, datos);
  document.documentElement.dataset.motor = "error";
  actualizarBoton();
}

function iniciarMotor() {
  if (S.worker) S.worker.terminate();
  S.worker = null;
  liberarUrlWorker();
  rechazarTodo({ clave: "e.python", original: CANCELADO });
  S.iniciado = false;
  S.paso = 0;
  delete document.documentElement.dataset.motor;
  $("motor").classList.remove("falla");
  $("motor-reintentar").hidden = true;
  $("motor-avance").hidden = false;
  $("motor-avance").value = 0;
  poner("motor-texto", "u.preparando");
  let inicio;
  try {
    S.worker = crearTrabajador();
    inicio = pedir("iniciar", { config: R.config, motor: R.motor,
      recursos: { version: R.config.geochem, catalogo: R.catalogo, mensajes: R.mensajes, textos: R.textos } });
  } catch (error) {
    // Algunos visores prohíben crear el worker, y new Worker falla de inmediato
    inicio = Promise.reject({ original: String(error), inicio: true });
  }
  const propio = S.worker;
  const lento = setTimeout(() => {
    if (propio !== S.worker) return;
    $("motor-reintentar").hidden = false;
    poner("motor-texto", "u.lento");
  }, 60000);
  S.listo = inicio.then((catalogo) => {
    cargarCatalogo(catalogo);
    S.iniciado = true;
    $("motor-avance").hidden = true;
    $("motor-reintentar").hidden = true;
    poner("motor-texto", "u.listo", { version: R.config.geochem });
    document.documentElement.dataset.motor = "listo";
    actualizarBoton();
  }, (error) => {
    if (propio === S.worker && error.original !== CANCELADO) motorDetenido(...explicarInicio(error));
    throw error;
  }).finally(() => clearTimeout(lento));
  S.listo.catch(() => {});
}

function explicarInicio({ original, inicio }) {
  const ultima = String(original || "").split("\n").filter(Boolean).pop();
  const datos = { detalle: ultima ? ultima.slice(0, 200) : de("u.sin_detalle"), consejo: de("u.consejo") };
  if (inicio) return ["u.bloqueado", datos];
  if (S.paso >= PASOS_DE_DESCARGA) return ["u.interno", datos];
  return [navigator.onLine ? "u.red" : "u.sin_red", datos];
}

/* ---------- Datos ---------- */
const esLibro = (nombre) => /\.xls[xm]$/i.test(nombre);

async function cargar(nombre, bytes, esEjemplo = false) {
  S.archivo = { nombre, bytes, esEjemplo };
  S.info = null;
  S.args = {};
  for (const id of ["separador", "decimal", "codificacion"]) $(id).value = "auto";
  $("hoja").replaceChildren();
  await leer(false);
}

/* conservar: mantiene los ejes elegidos; valorArg descarta los que ya no existen. */
async function leer(conservar) {
  const { archivo } = S;
  if (!archivo) return;
  const lectura = ++S.lecturas;
  S.leyendo = true;
  actualizarBoton();
  limpiarResultado();
  mostrarError(null);
  poner("estado", S.iniciado ? "u.leyendo" : "u.en_espera");
  try {
    await S.listo;
    const separador = $("separador").value;
    const info = await pedir("abrir", { nombre: archivo.nombre, opciones: {
      separador: separador === "tab" ? "\t" : separador, decimal: $("decimal").value,
      codificacion: $("codificacion").value, hoja: $("hoja").value,
    } }, archivo.bytes);
    if (lectura !== S.lecturas) return;
    S.leyendo = false;
    S.info = info;
    if (!conservar) S.args = {};
    poner("estado", null);
    pintarLectura();
    pintarGrupos();
    if (!conservar) elegirDiagramaInicial();
  } catch (error) {
    if (lectura !== S.lecturas || error.original === CANCELADO) return;
    S.leyendo = false;
    S.info = null;
    poner("estado", null);
    // Si falla una hoja del libro, se puede elegir otra
    const libro = esLibro(archivo.nombre);
    if (libro && error.lectura) pintarHojas(error.lectura);
    $("lectura").hidden = !S.iniciado || (libro && !error.lectura);
    $("formato-csv").hidden = libro;
    $("caja-hoja").hidden = !libro;
    $("caja-vista").hidden = true;
    poner("resumen", null);
    $("avisos-lectura").replaceChildren();
    if (S.iniciado) mostrarError(error);
  }
  pintarTodo();
}

function pintarHojas(lectura) {
  $("hoja").replaceChildren(...lectura.hojas.map((x) => opcionDom(x, x, x === lectura.hoja)));
}

function pintarLectura() {
  const { info } = S;
  const { lectura } = info;
  const libro = lectura.tipo === "xlsx";
  $("lectura").hidden = false;
  $("caja-vista").hidden = false;
  $("formato-csv").hidden = libro;
  $("caja-hoja").hidden = !libro;
  if (libro) pintarHojas(lectura);
  const nombres = { ",": "u.s_coma", ";": "u.s_punto_coma", "\t": "u.s_tab", ".": "u.s_punto" };
  poner("resumen", libro ? "u.resumen_xlsx" : "u.resumen_csv", {
    archivo: S.archivo.nombre, filas: info.filas, columnas: info.columnas.length,
    ...(libro ? { hoja: lectura.hoja } : { separador: de(nombres[lectura.separador]),
      decimal: de(nombres[lectura.decimal]), codificacion: lectura.codificacion === "utf-8" ? "UTF-8" : "Latin-1" }),
  });
  const avisos = [...info.avisos];
  if (S.archivo.esEjemplo) avisos.unshift({ nivel: "info", clave: "a.sinteticos" });
  const conComa = info.columnas.filter((c) => c.con_coma > 0).map((c) => c.nombre);
  if (conComa.length) avisos.push({ nivel: "aviso", clave: "a.con_coma", datos: { nombres: conComa.slice(0, 6) } });
  if (info.columnas.length > COLUMNAS_VISTA) avisos.push({ nivel: "info", clave: "a.vista", datos: { n: COLUMNAS_VISTA } });
  pintarAvisos($("avisos-lectura"), avisos);
  $("vista").replaceChildren(
    h("thead", {}, h("tr", {}, ...info.columnas.slice(0, COLUMNAS_VISTA).map((c) => h("th", { scope: "col", textContent: c.nombre, title: c.nombre })))),
    h("tbody", {}, ...info.vista.map((fila) => h("tr", {}, ...fila.map((x) => h("td", { textContent: x, title: x }))))));
}

function pintarAvisos(lista, avisos) {
  lista.replaceChildren(...avisos.map((a) =>
    h("li", { clase: a.nivel, textContent: t(a.clave, a.datos), title: a.original || "" })));
}

function pintarGrupos() {
  if (!S.info) {
    $("grupo").replaceChildren(opcionDom("", t("u.sin_grupos")));
    return;
  }
  const anterior = $("grupo").dataset.archivo === S.archivo.nombre ? $("grupo").value : null;
  const aptas = S.info.columnas.filter((c) => c.distintos > 0 && c.distintos <= 50);
  const numerica = (c) => c.numerica || c.parcial;
  const conjunto = (etiqueta, columnas) => (columnas.length
    ? [h("optgroup", { label: etiqueta }, ...columnas.map((c) => opcionDom(c.nombre, `${c.nombre} (${c.distintos})`)))]
    : []);
  $("grupo").replaceChildren(opcionDom("", t("u.sin_grupos")),
    ...conjunto(t("u.g_categorias"), aptas.filter((c) => !numerica(c))),
    ...conjunto(t("u.g_numericas"), aptas.filter(numerica)));
  $("grupo").dataset.archivo = S.archivo.nombre;
  if (anterior === null) $("grupo").value = S.archivo.esEjemplo ? S.info.columnas[1].nombre : "";
  else $("grupo").value = aptas.some((c) => c.nombre === anterior) ? anterior : "";
}

/* ---------- Reconocimiento de columnas ---------- */
/* La página no convierte ni pide confirmar: una columna se usa por su nombre y unidad, o
   se explica cómo corregir el archivo. Todo sale de las casillas y opciones actuales. */
const diagrama = () => DIAGRAMAS.get($("diagrama").value);

/* Unidades que espera el diagrama, igual que _contexto en motor.py. */
function contexto(d = diagrama()) {
  if (d.tabla !== "aguas") return "rocas";
  if ("units" in d.opciones) return valorOpcion("units", d);
  return "trace_units" in d.opciones ? valorOpcion("trace_units", d) : "mg/L";
}
const reconocidas = (d) => S.info.reconocimiento[`${+S.pasos.espacios}${+S.pasos.nombres}`][contexto(d)];

/* {componente: columna} */
function asignadas(d) {
  const { exactas, renombradas } = reconocidas(d);
  return { ...exactas, ...renombradas };
}

const hierroCalculable = () => {
  const a = asignadas();
  return S.pasos.feot && !a.FeOT && Boolean(a.FeO || a.Fe2O3);
};
const mgCalculable = () => Boolean(asignadas().MgO && (asignadas().FeOT || hierroCalculable()))
  && !S.info.columnas.some((c) => c.nombre.trim() === "Mg#");

/* Unidad que toma geochem, con el valor que usa el catálogo («ug/L»). */
function unidadEsperada(comp) {
  if (comp === "pH") return "";
  const actual = contexto();
  if (actual === "ug/L") return comp === "Li" || comp === "B" ? "ug/L" : "mg/L";
  if (actual !== "rocas") return actual;
  if (esDe(comp, "oxidos")) return "wt%";
  return esDe(comp, "elementos") ? "ppm" : "mg/L";
}
const escribirUnidad = (unidad) => (unidad || "").replace("ug", "µg");

/* Por qué no se usa una columna, y cómo corregirlo. */
function explicarPendiente(p) {
  const datos = { columna: p.columna, componente: p.componente, unidad: escribirUnidad(p.unidad), esperada: escribirUnidad(p.esperada) };
  const opcion = p.motivo === "unidad" && ["units", "trace_units"].find((id) => id in diagrama().opciones
    && (id === "units" || p.componente === "Li" || p.componente === "B")
    && C.opciones[id].opciones.some((o) => o.valor === p.unidad));
  return opcion ? t("dec.unidad_opcion", { ...datos, opcion: de(`op.${opcion}`) }) : t(`dec.${p.motivo}`, datos);
}

/* Requisitos sin ninguna columna, como textos «FeOT / FeO / Fe2O3». */
function faltantes() {
  const a = asignadas();
  return necesidades().grupos.filter((g) => !g.some((c) => a[c])).map((g) => g.join(" / "));
}

/* Avisos breves, fuera de la sección plegada: solo lo que impide o altera este diagrama. */
function pintarDecisiones() {
  const caja = $("decisiones");
  if (!S.info) {
    caja.replaceChildren();
    return;
  }
  const d = diagrama();
  const a = asignadas();
  const { grupos, opcionales } = necesidades();
  const usa = new Set([...grupos.flat(), ...opcionales]);
  const nodos = [];
  const faltan = faltantes();
  if (faltan.length) nodos.push(h("p", { clase: "peligro", textContent: t("dec.faltan", { nombres: faltan }) }));
  if (!S.pasos.feot && grupos.some((g) => g.includes("FeOT")) && !a.FeOT && (a.FeO || a.Fe2O3)) {
    nodos.push(h("p", { clase: "peligro", textContent: t("dec.feot", { paso: de("p.feot") }) }));
  }
  if ("iron" in d.opciones && !valorOpcion("iron")) nodos.push(h("p", { clase: "peligro", textContent: t("dec.hierro") }));
  for (const comp of usa) {
    if (!a[comp] || !esDe(comp, "oxidos") || d.tabla === "aguas") continue;
    const maximo = columnaInfo(a[comp]).max;
    if (maximo > 100) nodos.push(h("p", { clase: "peligro", textContent: t("dec.mayor_100", { componente: comp, maximo: numero(maximo) }) }));
  }
  for (const p of reconocidas().pendientes) {
    if (usa.has(p.componente)) nodos.push(h("p", { clase: "sugerencia", textContent: explicarPendiente(p) }));
  }
  caja.replaceChildren(...nodos);
}

const columnaInfo = (nombre) => S.info.columnas.find((c) => c.nombre === nombre);

/* Sección plegable y opcional: verificación, nombres que se deben usar y plantillas. */
function pintarColumnas() {
  const partes = [];
  const nodos = [];
  if (S.info) {
    const r = reconocidas();
    const renombradas = Object.entries(r.renombradas);
    partes.push(t("u.n_reconocidas", { n: Object.keys(asignadas()).length }));
    if (renombradas.length) partes.push(t("u.n_renombradas", { n: renombradas.length }));
    if (r.pendientes.length) partes.push(t("u.n_pendientes", { n: r.pendientes.length }));
    if (r.desconocidas.length) partes.push(t("u.n_desconocidas", { n: r.desconocidas.length }));
    const faltan = faltantes();
    if (faltan.length) partes.push(t("u.n_faltan", { nombres: faltan }));
    nodos.push(nota(t("u.col_intro")));
    if (renombradas.length) nodos.push(h("p", { textContent: t("u.col_renombradas", { nombres: renombradas.map(([comp, columna]) => `${columna} → ${comp}`) }) }));
    if (r.desconocidas.length) nodos.push(h("p", { textContent: t("u.col_desconocidas", { nombres: r.desconocidas }) }));
    if (r.relegadas.length) nodos.push(h("p", { textContent: t("u.col_relegadas", { nombres: r.relegadas.map((p) => `${p.columna} (${p.componente})`) }) }));
    nodos.push(...r.pendientes.map((p) => h("p", { clase: "sugerencia", textContent: explicarPendiente(p) })));
    nodos.push(tablaColumnas());
  } else {
    partes.push(t("u.columnas.sin_tabla"));
  }
  $("columnas-cabecera").textContent = `${t("u.columnas")}: ${partes.join(" · ")}`;
  const { oxidos, elementos, iones, otros } = C.componentes;
  nodos.push(h("h3", { textContent: t("u.nombres") }));
  for (const [clave, nombres] of [["u.nombres_oxidos", oxidos], ["u.nombres_elementos", elementos], ["u.nombres_iones", [...iones, ...otros]]]) {
    nodos.push(h("p", {}, h("strong", { textContent: t(clave) }), " ", h("span", { clase: "nombres", textContent: nombres.join(", ") })));
  }
  nodos.push(nota(t("u.nombres_nota")), h("p", { clase: "fila" },
    ...[["rocas", "rocks", [...oxidos, ...elementos]], ["aguas", "waters", [...otros, ...iones]]].map(([id, archivo, nombres]) =>
      h("button", { type: "button", id: `plantilla-${id}`, textContent: t(`u.plantilla_${id}`),
        onclick: () => guardarArchivo(`geochem_template_${archivo}.csv`, `Sample,Group,${nombres.join(",")}\n`, "text/csv") }))));
  $("columnas").replaceChildren(...nodos);
}

function tablaColumnas() {
  const a = asignadas();
  const { grupos, opcionales } = necesidades();
  const usados = [...grupos.flat(), ...opcionales].filter((c) => a[c]);
  const encabezado = ["componente", "columna", "unidad", "rango", "vacias"];
  const filas = usados.map((comp) => {
    const info = columnaInfo(a[comp]);
    const rango = info.min === null ? "–" : `${numero(info.min)} – ${numero(info.max)}`;
    return [comp, info.nombre, escribirUnidad(unidadEsperada(comp)), rango, String(info.faltantes)];
  });
  if (!filas.length) return null;
  return h("div", { clase: "deslizable", tabIndex: 0, role: "region", "aria-label": t("u.col_tabla") }, h("table", {},
    h("caption", { textContent: t("u.col_tabla") }),
    h("thead", {}, h("tr", {}, ...encabezado.map((x) => h("th", { scope: "col", textContent: t(`u.col_${x}`) })))),
    h("tbody", {}, ...filas.map((fila) => h("tr", {}, ...fila.map((x) => h("td", { textContent: x, title: x })))))));
}

/* ---------- Preprocesamiento ---------- */
function pintarPasos() {
  const d = diagrama();
  const aguas = d.tabla === "aguas";
  const nodos = (aguas ? PASOS.slice(0, 2) : PASOS).map((paso) => casilla(`paso-${paso}`, t(`p.${paso}`), S.pasos[paso],
    (activa) => { S.pasos[paso] = activa; }, t(`p.${paso}.ayuda`)));
  if (!aguas) {
    const admite = "closure" in d.opciones;
    nodos.push(casilla("paso-closure", t("p.closure"), admite && valorOpcion("closure"),
      (activa) => { S.opciones[d.id].closure = activa; }, t(admite ? "p.closure.ayuda" : "p.closure.no"), !admite));
  }
  nodos.push(h("p", { clase: "nota" }, h("strong", { textContent: t("p.fijo") }), ` ${t(aguas ? "p.fijo.aguas" : "p.fijo.rocas")}`));
  $("pasos").replaceChildren(...nodos);
}

/* ---------- Diagramas ---------- */
function pintarMenu() {
  const elegido = $("diagrama").value || "TAS";
  const nombre = (d) => {
    const propio = t(`d.${d.id}.nombre`);
    return S.info && !disponible(d) ? t("u.faltan_menu", { nombre: propio }) : propio;
  };
  $("diagrama").replaceChildren(...C.familias.map((f) => h("optgroup", { label: t(`fam.${f}`) },
    ...C.diagramas.filter((d) => d.familia === f).map((d) => opcionDom(d.id, nombre(d), d.id === elegido)))));
}

/* Alguna variante tiene todas sus columnas reconocidas. */
function disponible(d) {
  const a = asignadas(d);
  const tiene = (c) => a[c];
  const cumple = (items) => items.every((i) => (i.una_de || [i]).some(tiene));
  if (d.tabla === "general") return true;
  if (d.id === "spider") return C.listas_elementos.normalizables.some(tiene);
  const variantes = d.argumentos.find((x) => x.nombre === "kind")?.opciones || [{}];
  const hierros = "iron" in d.opciones ? C.opciones.iron.opciones : [{}];
  return variantes.some((v) => hierros.some((h) => cumple(columnasDe(d, { "arg.kind": v.valor,
    "opt.iron": h.valor === "medido" ? null : h.valor }).requeridas)));
}

function columnasDe(d, valores) {
  const requeridas = [], opcionales = [];
  for (const id of Object.keys(d.opciones)) {
    const def = C.opciones[id], clave = `${def.destino}.${def.clave}`;
    const valor = valorOpcion(id, d);
    if (!(clave in valores)) valores[clave] = id === "iron" && valor === "medido" ? null : valor;
  }
  for (const regla of d.reglas) {
    const activa = Object.entries(regla.when || {}).every(([clave, condicion]) => {
      const v = valores[clave];
      if (condicion.in) return condicion.in.includes(v);
      if (condicion.not_in) return !condicion.not_in.includes(v);
      return condicion.contains.every((x) => v.includes(x));
    });
    if (!activa) continue;
    if (regla.role === "required") requeridas.push(...regla.items);
    else opcionales.push(...regla.all_of);
  }
  if (S.pasos.feot && opcionales.includes("FeOT")) opcionales.push("FeO", "Fe2O3");
  return { requeridas, opcionales };
}

function elegirDiagramaInicial() {
  if (diagrama().tabla !== "general" && disponible(diagrama())) return;
  const piper = DIAGRAMAS.get("piper");
  const primero = disponible(piper) ? piper : C.diagramas.find((d) => d.tabla !== "general" && disponible(d));
  if (primero) $("diagrama").value = primero.id;
}

function valorOpcion(id, d = diagrama()) {
  const propias = (S.opciones[d.id] ??= {});
  return id in propias ? propias[id] : d.opciones[id];
}

/* Valor de un argumento. Un eje elegido que ya no existe (otra tabla, o FeOT con su paso
   desactivado) no se conserva oculto: lo que se ve en los controles es lo que se envía. */
function valorArg(arg, columnas) {
  const elegido = S.args[diagrama().id]?.[arg.nombre];
  if (arg.tipo === "opcion") return elegido ?? arg.defecto;
  if (arg.tipo === "elementos") return elegido ?? C.listas_elementos[arg.defecto];
  if (!S.info) return arg.tipo === "columna" ? "" : [];
  const lista = columnas ?? columnasGraficables(arg.nombre);
  const validas = new Set(lista.map(([ref]) => ref));
  const porComponente = new Map(lista.filter(([, , comp]) => comp).map(([ref, , comp]) => [comp, ref]));
  const referencia = (componentes) => componentes.map((c) => porComponente.get(c)).find(Boolean) ?? "";
  const elegir = (ref, defecto) => ref === "" || validas.has(ref) ? ref : referencia(defecto);
  if (arg.tipo === "columna") return elegir(elegido, arg.defecto);
  if (arg.tipo === "vertices") return arg.defecto.map((c, i) => elegir(elegido?.[i], c));
  return (elegido ?? arg.defecto.map((c) => referencia([c]))).filter((ref) => validas.has(ref));
}

function columnasGraficables(argumento) {
  const compPorColumna = new Map(Object.entries(asignadas()).map(([comp, columna]) => [columna, comp]));
  const procesables = new Set(S.info.componentes_numericos);
  const lista = [];
  for (const c of S.info.columnas) {
    const comp = compPorColumna.get(c.nombre);
    // La rueda puede recuperar datos reconocidos aunque predominen los textos en bruto.
    if (!c.numerica && !c.parcial && !(S.pasos.numeros && procesables.has(comp))) continue;
    const etiqueta = c.repetida ? t("u.eje_duplicado", { columna: c.nombre })
      : comp && comp !== c.nombre.trim() ? `${c.nombre} → ${comp}` : c.nombre;
    lista.push([`col:${c.nombre}`, etiqueta, comp]);
  }
  if (hierroCalculable()) lista.push(["calc:FeOT", t("u.feot_calculado"), "FeOT"]);
  // Solo harker calcula Mg#, y solo en el eje X
  if (diagrama().id === "harker" && argumento === "x_col" && mgCalculable()) lista.push(["calc:Mg#", t("u.mg_calculado"), "Mg#"]);
  return lista;
}

/* Envuelve un cambio de la interfaz: lo aplica y vuelve a pintar los paneles. */
function cambiar(funcion, { repintar = true, foco } = {}) {
  return (evento) => {
    const destino = foco || evento.target.id;
    funcion(evento);
    if (repintar) pintarTodo(destino);
    else marcarAntigua();
  };
}

function pintarArgumentos() {
  const d = diagrama();
  $("diagrama-resumen").textContent = t(`d.${d.id}.uso`, { uso: d.scope.use_for });
  $("diagrama-alcance").textContent = t(`d.${d.id}.evitar`, { evitar: d.scope.avoid.join(" ") });
  $("argumentos").replaceChildren(...d.argumentos.map(controlArgumento));
}

function controlArgumento(arg) {
  const propios = S.args[diagrama().id] ??= {};
  const id = `arg-${arg.nombre}`;
  const base = `arg.${diagrama().id}.${arg.nombre}`;
  const columnas = S.info && ["columna", "columnas", "vertices"].includes(arg.tipo)
    ? columnasGraficables(arg.nombre) : undefined;
  const valor = valorArg(arg, columnas);
  const guardar = (x) => { propios[arg.nombre] = x; };
  if (arg.tipo === "opcion") {
    return campo(id, t(`${base}.etiqueta`), h("select", { id, onchange: cambiar((e) => guardar(e.target.value)) },
      ...arg.opciones.map((o) => opcionDom(o.valor, t(`${base}.${o.valor}`), o.valor === valor))));
  }
  if (arg.tipo === "elementos") return controlElementos(valor, guardar);
  if (!S.info) return nota(t("u.carga_ejes"));
  if (arg.tipo === "columna") return campo(id, t(`${base}.etiqueta`), selectorColumna(id, valor, guardar, columnas));
  if (arg.tipo === "vertices") {
    return h("div", { clase: "rejilla" }, ...[0, 1, 2].map((i) => campo(`${id}-${i}`, t(`${base}.etiqueta.${i}`),
      selectorColumna(`${id}-${i}`, valor[i], (x) => guardar(valor.map((v, j) => (j === i ? x : v))), columnas))));
  }
  const casillas = columnas.map(([ref, texto], i) => casilla(
    `${id}-${i}`, texto, valor.includes(ref), (activa) => {
      const otras = valor.filter((x) => x !== ref);
      guardar(activa ? [...otras, ref] : otras);
    }));
  return h("fieldset", {}, h("legend", { textContent: t(`${base}.etiqueta`) }), h("div", { clase: "lista-col" }, ...casillas));
}

function controlElementos(valor, guardar) {
  const texto = valor.join(", ");
  const listas = [["multielemental", "u.l_multi"], ["ree", "u.l_ree"]];
  const actual = listas.find(([k]) => C.listas_elementos[k].join(", ") === texto);
  return h("div", {},
    campo("lista-elementos", t("u.lista_elementos"), h("select", { id: "lista-elementos",
      onchange: cambiar((e) => { if (e.target.value) guardar([...C.listas_elementos[e.target.value]]); }) },
    ...listas.map(([k, clave]) => opcionDom(k, t(clave), actual?.[0] === k)),
    opcionDom("", t("u.l_otra"), !actual))),
    campo("arg-elements", t("u.elementos_orden"), h("textarea", { id: "arg-elements", rows: 3, value: texto,
      spellcheck: false, onchange: cambiar((e) => guardar(e.target.value.split(/[\s,;]+/).filter(Boolean))) })));
}

function campo(id, etiqueta, control, ayuda) {
  if (ayuda) control.setAttribute("aria-describedby", `${id}-ayuda`);
  return h("div", { clase: "campo" }, h("label", { for: id, textContent: etiqueta }), control,
    ayuda ? h("p", { clase: "nota", id: `${id}-ayuda`, textContent: ayuda }) : null);
}

function casilla(id, etiqueta, activa, alCambiar, ayuda, apagada = false) {
  const control = h("input", { type: "checkbox", id, checked: activa, disabled: apagada, onchange: cambiar((e) => alCambiar(e.target.checked)) });
  if (ayuda) control.setAttribute("aria-describedby", `${id}-ayuda`);
  return h("div", { clase: apagada ? "apagada" : "" }, h("label", { clase: "casilla", for: id }, control, h("span", { textContent: etiqueta })),
    ayuda ? h("p", { clase: "nota sangria", id: `${id}-ayuda`, textContent: ayuda }) : null);
}

function selectorColumna(id, valor, alCambiar, columnas) {
  return h("select", { id, onchange: cambiar((e) => alCambiar(e.target.value)) },
    opcionDom("", t("u.elige_columna"), !valor),
    ...columnas.map(([ref, texto]) => opcionDom(ref, texto, ref === valor)));
}

/* Componentes que usa el diagrama con las opciones actuales. En los gráficos generales
   son los de las columnas elegidas como ejes, y ninguno es obligatorio. */
function necesidades() {
  const d = diagrama();
  if (d.tabla === "general") {
    const refs = new Set(d.argumentos.flatMap((arg) => valorArg(arg)));
    const a = asignadas();
    const comps = new Set(Object.keys(a).filter((c) => refs.has(`col:${a[c]}`)));
    if (refs.has("calc:Mg#")) comps.add("MgO").add("FeOT");
    if (S.pasos.feot && (refs.has("calc:FeOT") || comps.has("FeOT"))) comps.add("FeO").add("Fe2O3");
    return { grupos: [], opcionales: [...comps] };
  }
  const valores = Object.fromEntries(d.argumentos.map((a) => [`arg.${a.nombre}`, valorArg(a)]));
  const { requeridas, opcionales } = columnasDe(d, valores);
  if (valores["arg.elements"]) opcionales.push(...valores["arg.elements"].filter((e) => CLASE.has(e)));
  const vistos = new Set();
  const nuevo = (c) => !vistos.has(c) && vistos.add(c);
  const grupos = requeridas.map((i) => (i.una_de || [i]).filter(nuevo)).filter((g) => g.length);
  return { grupos, opcionales: opcionales.filter(nuevo) };
}

/* ---------- Opciones ---------- */
function pintarOpciones() {
  const ids = Object.keys(diagrama().opciones).filter((i) => i !== "closure");
  $("opciones").replaceChildren(...ids.filter((i) => !FORMATO.includes(i)).flatMap(controlOpcion));
  $("opciones-formato").replaceChildren(...ids.filter((i) => FORMATO.includes(i)).flatMap(controlOpcion));
}

function controlOpcion(id) {
  const def = C.opciones[id];
  const propias = (S.opciones[diagrama().id] ??= {});
  const guardar = (x) => { propias[id] = x; };
  const dom = `op-${id}`;
  const etiqueta = t(`op.${id}`);
  const ayuda = def.ayuda ? t(`op.${id}.ayuda`) : "";
  const opciones = (elegida) => def.opciones.map((o, i) => opcionDom(o.valor, t(`op.${id}.${o.valor}`), o.valor === elegida));
  if (def.tipo === "columna_libre") return [controlRotulo(dom, etiqueta, propias, id)];
  const valor = valorOpcion(id);
  if (def.tipo === "booleano") return [casilla(dom, etiqueta, valor, guardar, ayuda)];
  if (def.tipo === "opcion") {
    return [campo(dom, etiqueta, h("select", { id: dom, onchange: cambiar((e) => guardar(e.target.value)) }, ...opciones(valor)), ayuda)];
  }
  if (def.tipo === "varias") {
    return [h("fieldset", {}, h("legend", { textContent: etiqueta }), ...def.opciones.map((o, i) => casilla(
      `${dom}-${o.valor}`, t(`op.${id}.${o.valor}`), valor.includes(o.valor), (activa) => guardar(def.opciones.map((x) => x.valor)
        .filter((x) => (x === o.valor ? activa : valor.includes(x)))))))];
  }
  if (def.tipo === "hierro") {
    const clase = valor && typeof valor === "object" ? "razon" : valor || "";
    const nodos = [campo(dom, etiqueta, h("select", { id: dom, required: true, onchange: cambiar((e) =>
      guardar(e.target.value === "razon" ? { razon: "0.15" } : e.target.value || null)) },
    opcionDom("", t("u.elige_opcion"), !clase), ...opciones(clase)), ayuda)];
    if (clase === "razon") {
      nodos.push(campo("op-razon", t("u.razon"), h("input", { type: "number", id: "op-razon", min: 0, max: 10, step: "any",
        value: valor.razon, oninput: cambiar((e) => guardar({ razon: e.target.value }), { repintar: false }) })));
    }
    return nodos;
  }
  if (def.tipo === "texto") {
    return [campo(dom, etiqueta, h("input", { type: "text", id: dom, maxLength: 200, value: valor ?? "", disabled: valor === "",
      oninput: cambiar((e) => guardar(e.target.value || null), { repintar: false }) }), ayuda),
    casilla(`${dom}-sin`, t("u.sin_titulo"), valor === "", (activa) => guardar(activa ? "" : null))];
  }
  const vacio = def.vacio ? t(`op.${id}.vacio`) : "";
  if (def.tipo === "numeros") {
    return [campo(dom, etiqueta, h("input", { type: "text", id: dom, value: (valor || []).join("; "),
      oninput: cambiar((e) => guardar(e.target.value.split(/[;\s]+/).filter(Boolean).map((x) => x.replace(",", "."))), { repintar: false }) }),
    [ayuda, t("u.numeros_ayuda"), vacio && t("u.numeros_vacio", { vacio })].filter(Boolean).join(" "))];
  }
  return [campo(dom, etiqueta, h("input", { type: "number", id: dom, min: def.min, max: def.max, step: def.entero ? 1 : "any",
    value: valor ?? "", placeholder: vacio,
    oninput: cambiar((e) => guardar(e.target.value === "" && vacio ? null : e.target.value), { repintar: false }) }), ayuda)];
}

function controlRotulo(dom, etiqueta, propias, id) {
  const columnas = S.info ? S.info.columnas.map((c) => c.nombre) : [];
  // geochem usa la columna «Sample» si existe: se muestra elegida, para que se vea
  if (!columnas.includes(propias[id])) propias[id] = columnas.includes("Sample") ? "Sample" : null;
  return campo(dom, etiqueta, h("select", { id: dom, onchange: cambiar((e) => { propias[id] = e.target.value || null; }) },
    ...(columnas.includes("Sample") ? [] : [opcionDom("", t("u.fila"), !propias[id])]),
    ...columnas.map((c) => opcionDom(c, c, c === propias[id]))));
}

/* ---------- Graficar ---------- */
function construirPedido() {
  const d = diagrama();
  return {
    diagrama: d.id, args: Object.fromEntries(d.argumentos.map((a) => [a.nombre, valorArg(a)])),
    opciones: { ...S.opciones[d.id] }, pasos: { ...S.pasos },
    grupo: $("grupo").value || null,
  };
}

function actualizarBoton() {
  $("graficar").disabled = !S.iniciado || !S.info || S.ocupado || S.leyendo;
  $("cancelar").hidden = !S.iniciado || !(S.ocupado || S.leyendo || S.exportando);
  // Mientras se dibuja, Python ya no tiene la figura que se ve en pantalla
  for (const id of ["bajar-svg", "bajar-png"]) $(id).disabled = !S.iniciado || S.ocupado || S.leyendo || S.exportando;
}

function marcarAntigua() {
  $("antigua").hidden = $("salida").hidden || JSON.stringify(construirPedido()) === S.firma;
}

function pintarTodo(foco) {
  if (!C) return;
  pintarMenu();
  pintarArgumentos();
  pintarOpciones();
  pintarPasos();
  pintarDecisiones();
  pintarColumnas();
  actualizarBoton();
  marcarAntigua();
  // Los controles se rehacen: el foco del teclado debe seguir en el mismo sitio
  if (foco) $(foco)?.focus({ preventScroll: true });
}

function limpiarResultado() {
  $("salida").hidden = true;
  $("vacio").hidden = false;
  if (S.urlImagen) URL.revokeObjectURL(S.urlImagen);
  S.urlImagen = null;
  S.resultado = null;
}

function mostrarError(error) {
  S.error = error;
  const caja = $("error");
  caja.hidden = !error;
  caja.replaceChildren();
  if (!error) return;
  caja.append(h("p", { textContent: t(error.clave || "e.python", error.datos) }));
  if (error.avisos?.length) {
    const lista = h("ul");
    pintarAvisos(lista, error.avisos);
    caja.append(lista);
  }
  if (error.original) {
    caja.append(h("details", {}, h("summary", { textContent: t("u.original") }), h("pre", { textContent: error.original })));
  }
  $("vacio").hidden = true;
}

async function graficar() {
  if ($("graficar").disabled) return;
  const pedido = construirPedido();
  const firma = JSON.stringify(pedido);
  const lectura = S.lecturas;
  S.ocupado = true;
  actualizarBoton();
  poner("estado", "u.dibujando");
  mostrarError(null);
  try {
    const resultado = await pedir("graficar", pedido);
    if (lectura !== S.lecturas) return; // se cargó otra tabla mientras dibujaba
    limpiarResultado();
    S.resultado = { ...resultado, diagrama: pedido.diagrama };
    S.urlImagen = URL.createObjectURL(new Blob([resultado.svg], { type: "image/svg+xml" }));
    $("imagen").src = S.urlImagen;
    $("vacio").hidden = true;
    $("salida").hidden = false;
    poner("estado", "u.figura_lista", { conteo: textoConteo(resultado) });
    pintarResultado();
    S.firma = firma;
    marcarAntigua();
  } catch (error) {
    if (error.original === CANCELADO || lectura !== S.lecturas) return;
    limpiarResultado();
    mostrarError(error);
    poner("estado", "u.no_dibujo");
  } finally {
    S.ocupado = false;
    actualizarBoton();
  }
  if (matchMedia("(max-width:62rem)").matches) $("resultado").scrollIntoView();
}

function pintarResultado() {
  const r = S.resultado;
  const conteo = textoConteo(r);
  poner("conteo", conteo.clave, conteo.datos);
  $("imagen").alt = `${t(`d.${r.diagrama}.nombre`)}. ${t(conteo.clave, conteo.datos)}`;
  pintarAvisos($("avisos"), r.avisos.length ? r.avisos : [{ nivel: "info", clave: "a.nada" }]);
  $("original").textContent = r.original || t("u.sin_mensajes");
  $("codigo").textContent = r.codigo[S.idioma];
  const { referencias } = r;
  for (const panel of r.muestras) {
    if (!panel.excluded.length) continue;
    const titulo = [panel.panel, t("u.excluidas")].filter(Boolean).join(": ");
    const filas = panel.excluded.map((x) => x.index + 1).join(", ");
    $("avisos").append(h("li", {}, h("details", {}, h("summary", { textContent: titulo }), filas)));
  }
  $("referencias").replaceChildren(...(referencias.length ? referencias.map(lineaReferencia)
    : [h("li", { textContent: t("u.sin_referencias") })]));
}

function lineaReferencia(clave) {
  const ref = C.referencias[clave];
  const enlace = ref.doi && h("a", { href: `https://doi.org/${encodeURI(ref.doi)}`, rel: "noopener noreferrer", textContent: `doi:${ref.doi}` });
  return h("li", {}, `${ref.citation} `, enlace);
}

function textoConteo({ filas, conteo }) {
  const datos = { filas, n: conteo.dibujadas, minimo: conteo.minimo };
  const varia = conteo.minimo !== undefined && conteo.minimo !== conteo.dibujadas;
  return de(varia ? "u.conteo_paneles" : "u.conteo", datos);
}

/* ---------- Descargas ---------- */
function guardarArchivo(nombre, contenido, tipo) {
  const url = URL.createObjectURL(new Blob([contenido], { type: tipo }));
  const enlace = h("a", { href: url, download: nombre });
  document.body.append(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

async function descargar(formato) {
  if (S.ocupado || S.leyendo || S.exportando || !S.resultado) return;
  const { figura, nombre } = S.resultado;
  S.exportando = true;
  actualizarBoton();
  try {
    const bytes = await pedir("exportar", { formato, texto: $("texto-svg").value, figura });
    guardarArchivo(`${nombre}.${formato}`, bytes, formato === "svg" ? "image/svg+xml" : "image/png");
  } catch (error) {
    if (error.original !== CANCELADO) mostrarError(error);
  } finally {
    S.exportando = false;
    actualizarBoton();
  }
}

async function copiar() {
  let copiado = true;
  try {
    await navigator.clipboard.writeText($("codigo").textContent);
  } catch {
    // Sin permiso o sin contexto seguro: copia lo seleccionado
    getSelection().selectAllChildren($("codigo"));
    copiado = document.execCommand("copy");
  }
  poner("copiar", copiado ? "u.copiado" : "u.copia_manual");
  setTimeout(() => poner("copiar", "u.copiar"), 2500);
}

/* ---------- Eventos ---------- */
/* Olvida la tabla actual, su lectura y cualquier selección en curso. */
function descartarTabla() {
  S.selecciones += 1;
  S.lecturas += 1;
  S.leyendo = false;
  S.archivo = null;
  S.info = null;
  $("lectura").hidden = true;
  limpiarResultado();
  mostrarError(null);
  poner("estado", null);
}

async function recibir(archivo) {
  if (!archivo) return;
  // Primero deja de valer lo anterior: si este archivo falla, no queda otra tabla activa
  descartarTabla();
  const seleccion = S.selecciones;
  try {
    if (archivo.size > MAX_MB * 1048576) throw de("e.archivo_grande", { maximo: MAX_MB });
    if (!/\.(csv|txt|tsv|xlsx|xlsm)$/i.test(archivo.name)) throw de("e.tipo_archivo");
    S.leyendo = true;
    pintarTodo();
    const bytes = new Uint8Array(await archivo.arrayBuffer());
    if (seleccion === S.selecciones) await cargar(archivo.name, bytes);
  } catch (error) {
    if (seleccion !== S.selecciones) return; // ya se eligió otra tabla
    S.leyendo = false;
    pintarTodo();
    mostrarError(error.clave ? error : { clave: "e.no_leido", original: String(error) });
  }
}

function cancelar() {
  const { leyendo } = S;
  iniciarMotor();
  if (!leyendo) {
    leer(true);
    return;
  }
  // La lectura cancelada no se repite: puede ser la tabla que no termina de abrirse
  descartarTabla();
  $("archivo").value = "";
  poner("estado", "u.lectura_cancelada");
  pintarTodo();
}

$("idioma").addEventListener("click", cambiarIdioma);
$("archivo").addEventListener("change", (e) => recibir(e.target.files[0]));
for (const boton of document.querySelectorAll("[data-ejemplo]")) {
  boton.addEventListener("click", () => {
    descartarTabla();
    $("archivo").value = "";
    const nombre = `synthetic_example_${boton.dataset.ejemplo === "aguas" ? "waters" : "rocks"}.csv`;
    cargar(nombre, new TextEncoder().encode(R.ejemplos[nombre]), true);
  });
}
for (const tipo of ["dragover", "dragleave", "drop"]) {
  $("zona").addEventListener(tipo, (e) => {
    e.preventDefault();
    $("zona").classList.toggle("encima", tipo === "dragover");
    if (tipo === "drop") recibir(e.dataTransfer.files[0]);
  });
}
for (const id of ["separador", "decimal", "codificacion"]) $(id).addEventListener("change", () => leer(true));
$("hoja").addEventListener("change", () => leer(false));
$("diagrama").addEventListener("change", () => pintarTodo("diagrama"));
$("grupo").addEventListener("change", marcarAntigua);
$("graficar").addEventListener("click", graficar);
$("bajar-svg").addEventListener("click", () => descargar("svg"));
$("bajar-png").addEventListener("click", () => descargar("png"));
$("copiar").addEventListener("click", copiar);
$("motor-reintentar").addEventListener("click", () => { iniciarMotor(); leer(true); });
$("cancelar").addEventListener("click", cancelar);

try {
  if (localStorage.getItem(CLAVE_IDIOMA) === "es") S.idioma = "es";
} catch { /* sin almacenamiento: inglés */ }
poner("copiar", "u.copiar");
traducirFijos();
pintarGrupos();
pintarTodo();
iniciarMotor();
})();
