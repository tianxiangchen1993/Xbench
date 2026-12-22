import fs from "node:fs/promises";
import process from "node:process";
import { pathToFileURL } from "node:url";

const artifactModule = process.env.TOPAS_ARTIFACT_TOOL;
if (!artifactModule) {
  throw new Error("TOPAS_ARTIFACT_TOOL must point to the bundled artifact-tool module");
}
const { SpreadsheetFile, Workbook } = await import(pathToFileURL(artifactModule).href);

const outputPath = process.argv[2];
if (!outputPath) {
  throw new Error("Usage: topas_report_excel.mjs OUTPUT.xlsx");
}

const payload = JSON.parse(await readStdin());
const workbook = Workbook.create();
const usedSheets = new Set();

function readStdin() {
  return new Promise((resolve, reject) => {
    let text = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (chunk) => (text += chunk));
    process.stdin.on("end", () => resolve(text));
    process.stdin.on("error", reject);
  });
}

function columnName(index) {
  let value = index + 1;
  let name = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    name = String.fromCharCode(65 + remainder) + name;
    value = Math.floor((value - 1) / 26);
  }
  return name;
}

function safeSheetName(value) {
  const base = String(value || "Sheet").replace(/[\\/*?:\[\]]/g, "_").slice(0, 31) || "Sheet";
  let name = base;
  let index = 1;
  while (usedSheets.has(name)) {
    const suffix = `_${index}`;
    name = `${base.slice(0, 31 - suffix.length)}${suffix}`;
    index += 1;
  }
  usedSheets.add(name);
  return name;
}

function nonEmptyRows(lines, width) {
  const rows = [];
  for (const line of lines.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || trimmed.startsWith("!") || trimmed.startsWith(";") ) {
      continue;
    }
    const values = trimmed.split(/\s+/).slice(0, width).map(Number);
    if (values.length === width && values.every(Number.isFinite)) {
      rows.push(values);
    }
  }
  return rows;
}

async function profileRows(method) {
  const [xyText, fitText] = await Promise.all([
    fs.readFile(method.profile_xy_path, "utf8"),
    fs.readFile(method.profile_fit_path, "utf8"),
  ]);
  const xy = nonEmptyRows(xyText, 2);
  const fit = nonEmptyRows(fitText, 3);
  const count = Math.min(xy.length, fit.length);
  return Array.from({ length: count }, (_, index) => [
    xy[index][0],
    fit[index][0],
    fit[index][1],
    fit[index][2],
  ]);
}

async function reflectionRows(method, phase) {
  if (!phase.hkl_path) {
    return [];
  }
  try {
    const text = await fs.readFile(phase.hkl_path, "utf8");
    return nonEmptyRows(text, 7);
  } catch {
    return [];
  }
}

function setWidths(sheet, widths, rowCount) {
  widths.forEach((width, index) => {
    const letter = columnName(index);
    sheet.getRange(`${letter}1:${letter}${Math.max(rowCount, 1)}`).format.columnWidth = width;
  });
}

function writeSheet(name, headers, rows, options = {}) {
  const sheet = workbook.worksheets.add(safeSheetName(name));
  sheet.showGridLines = false;
  const matrix = [headers, ...rows];
  const rowCount = matrix.length;
  const colCount = headers.length;
  const address = `A1:${columnName(colCount - 1)}${rowCount}`;
  const range = sheet.getRange(address);
  range.values = matrix;
  const header = sheet.getRange(`A1:${columnName(colCount - 1)}1`);
  header.format = {
    fill: "#D9E2F3",
    font: { bold: true, color: "#1F2937" },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    wrapText: true,
    borders: { preset: "all", style: "thin", color: "#9CA3AF" },
  };
  header.format.rowHeight = 28;
  if (rowCount > 1) {
    range.format.borders = {
      insideHorizontal: { style: "thin", color: "#E5E7EB" },
      outside: { style: "thin", color: "#9CA3AF" },
    };
  }
  if (options.numberFormats) {
    for (const [column, format] of Object.entries(options.numberFormats)) {
      sheet.getRange(`${column}2:${column}${rowCount}`).format.numberFormat = format;
    }
  }
  setWidths(sheet, options.widths || headers.map(() => 14), rowCount);
  sheet.freezePanes.freezeRows(1);
  if (options.freezeColumns) {
    sheet.freezePanes.freezeColumns(options.freezeColumns);
  }
  return sheet;
}

const summaryHeaders = [
  "sample", "method", "r_wp (%)", "r_exp (%)", "r_p (%)", "gof",
  "phase_count", "fraction_status", "candidate",
];
writeSheet("Summary", summaryHeaders, (payload.summary || []).map((row) => [
  row.sample, row.method, row.r_wp, row.r_exp, row.r_p, row.gof,
  row.phase_count, row.fraction_status, row.candidate,
]), {
  widths: [12, 10, 13, 13, 13, 13, 12, 28, 58],
  numberFormats: { C: "0.0000", D: "0.0000", E: "0.0000", F: "0.0000" },
  freezeColumns: 2,
});

const parameterHeaders = [
  "sample", "method", "phase", "space_group", "weight_percent", "weight_esd",
  "volume", "r_bragg", "a", "b", "c", "al", "be", "ga",
];
writeSheet("Parameters", parameterHeaders, (payload.parameters || []).map((row) => [
  row.sample, row.method, row.phase, row.space_group, row.weight_percent, row.weight_esd,
  row.volume, row.r_bragg, row.a, row.b, row.c, row.al, row.be, row.ga,
]), {
  widths: [12, 10, 30, 15, 15, 13, 15, 13, 13, 13, 13, 12, 12, 12],
  numberFormats: {
    E: "0.000", F: "0.000", G: "0.0000", H: "0.000",
    I: "0.000000", J: "0.000000", K: "0.000000", L: "0.000", M: "0.000", N: "0.000",
  },
  freezeColumns: 3,
});

const diagnosticHeaders = ["severity", "code", "message", "sample", "method", "phase", "source"];
writeSheet("Diagnostics", diagnosticHeaders, (payload.diagnostics || []).map((row) => [
  row.severity, row.code, row.message, row.sample, row.method, row.phase, row.source,
]), {
  widths: [12, 24, 70, 12, 10, 30, 60],
  freezeColumns: 2,
});

const sourceRows = [];
const reflectionIndexRows = [];
for (const method of payload.methods || []) {
  let profile = [];
  try {
    profile = await profileRows(method);
  } catch {
    profile = [];
  }
  writeSheet(`${method.sample}_${method.method}_profile`, ["x", "Yobs", "Ycalc", "Ydiff"], profile, {
    widths: [16, 16, 16, 16],
    numberFormats: { A: "0.000000", B: "0.000000", C: "0.000000", D: "0.000000" },
  });
  sourceRows.push([
    method.sample, method.method, "profile_xy", method.profile_xy_path, "",
  ]);
  sourceRows.push([
    method.sample, method.method, "profile_fit", method.profile_fit_path, "",
  ]);

  for (const phase of method.phases || []) {
    const values = await reflectionRows(method, phase);
    sourceRows.push([method.sample, method.method, "hkl", phase.hkl_path || "", phase.name]);
    reflectionIndexRows.push([
      method.sample, method.method, phase.name, values.length, phase.hkl_path || "",
    ]);
  }
}

writeSheet("Reflection_Index", [
  "sample", "method", "phase", "reflection_count", "hkl_source",
], reflectionIndexRows, {
  widths: [12, 10, 30, 18, 80],
  numberFormats: { D: "0" },
  freezeColumns: 3,
});

writeSheet("Sources", ["sample", "method", "kind", "path", "phase"], sourceRows, {
  widths: [12, 10, 16, 80, 30],
  freezeColumns: 3,
});

const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
