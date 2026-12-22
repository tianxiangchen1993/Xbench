import {useMemo} from 'react';

import type {GraphSpec, Range, SeriesSpec, StyleSpec} from '../api';

interface OriginChartProps {
  graph: GraphSpec;
  series: SeriesSpec[];
  style: StyleSpec;
  labels: Record<string, string>;
  xRange: Range;
  yRange: Range;
}

const MAJOR_TICK = 60;
const MINOR_TICK = 32;
const LABEL_GAP = 45;
const TITLE_GAP = 60;
// Width estimates use Arial estimated, allow room for y axis titles, and Origin Match automatic placement
const DIGIT_EM = 0.556;
const DOT_EM = 0.278;
const MINUS_EM = 0.333;

function decimalsOf(step: number): number {
  for (let digits = 0; digits <= 6; digits += 1) {
    if (Math.abs(step * 10 ** digits - Math.round(step * 10 ** digits)) < 1e-9) return digits;
  }
  return 6;
}

function ticks(range: Range): {major: number[]; minor: number[]; digits: number} {
  const [from, to, step] = range;
  const digits = decimalsOf(step);
  const major: number[] = [];
  const minor: number[] = [];
  const first = Math.ceil(from / step - 1e-9);
  const last = Math.floor(to / step + 1e-9);
  for (let index = first; index <= last && index - first < 200; index += 1) major.push(index * step);
  for (let index = first - 1; index <= last && index - first < 200; index += 1) {
    const value = (index + 0.5) * step;
    if (value > from && value < to) minor.push(value);
  }
  return {major, minor, digits};
}

function labelWidth(text: string, fontUnits: number): number {
  let em = 0;
  for (const char of text) em += char === '.' ? DOT_EM : char === '-' ? MINUS_EM : DIGIT_EM;
  return em * fontUnits;
}

function textUnits(text: string): number {
  let total = 0;
  for (const char of text) total += char.charCodeAt(0) > 0x2e80 ? 2 : 1;
  return total;
}

// Origin in titles \+(...) indicates superscript
function titleParts(title: string): Array<{text: string; sup: boolean}> {
  const parts: Array<{text: string; sup: boolean}> = [];
  const pattern = /\\\+\(([^)]*)\)/g;
  let last = 0;
  for (const match of title.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > last) parts.push({text: title.slice(last, index), sup: false});
    parts.push({text: match[1], sup: true});
    last = index + match[0].length;
  }
  if (last < title.length) parts.push({text: title.slice(last), sup: false});
  return parts;
}

function Title({title, fontUnits}: {title: string; fontUnits: number}) {
  return (
    <>
      {titleParts(title).map((part, index) => (
        <tspan key={index} fontSize={part.sup ? fontUnits * 0.65 : fontUnits} baselineShift={part.sup ? 'super' : undefined} dy={part.sup ? -fontUnits * 0.28 : index > 0 ? fontUnits * 0.28 : 0}>
          {part.text}
        </tspan>
      ))}
    </>
  );
}

export function OriginChart({graph, series, style, labels, xRange, yRange}: OriginChartProps) {
  const upp = style.units_per_pt;
  const {left, top, right, bottom} = style.plot_area;
  const tickFont = style.font_pt.tick * upp;
  const titleFont = style.font_pt.title * upp;
  const legendFont = style.font_pt.legend * upp;
  const axisWidth = style.axis_thickness_pt * upp;

  const sx = (value: number) => left + ((value - xRange[0]) / (xRange[1] - xRange[0])) * (right - left);
  const sy = (value: number) => bottom - ((value - yRange[0]) / (yRange[1] - yRange[0])) * (bottom - top);

  const xTicks = useMemo(() => ticks(xRange), [xRange]);
  const yTicks = useMemo(() => ticks(yRange), [yRange]);

  const yLabels = yTicks.major.map((value) => value.toFixed(yTicks.digits));
  const yLabelWidth = Math.max(0, ...yLabels.map((text) => labelWidth(text, tickFont)));
  const yTitleX = left - MAJOR_TICK - LABEL_GAP - yLabelWidth - TITLE_GAP - titleFont / 2;
  const xTitleY = bottom + MAJOR_TICK + LABEL_GAP + tickFont + TITLE_GAP + titleFont / 2 - 30;

  const paths = useMemo(
    () =>
      series.map((item) => {
        if (item.role === 'obs') return null;
        let path = '';
        for (let index = 0; index < item.x.length; index += 1) {
          path += `${index === 0 ? 'M' : 'L'}${sx(item.x[index]).toFixed(1)} ${sy(item.y[index]).toFixed(1)}`;
        }
        return path;
      }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [series, xRange, yRange, style],
  );

  const entries = series.map((item) => ({
    label: `${labels[item.sample_key]?.trim() || item.sample_key}${item.suffix}`,
    color: item.color,
    role: item.role,
  }));
  const showLegend = entries.length > 1;
  const legend = style.legend;
  const legendWidth = legend.line_sample_width + legend.char_width * Math.max(0, ...entries.map((entry) => textUnits(entry.label)));
  const legendHeight = legend.row_height * entries.length;
  const legendLeft =
    graph.legend_corner === 'bottom-left' ? left + legend.margin_left : right - legend.margin_right - legendWidth;
  const legendTop =
    graph.legend_corner === 'bottom-left' ? bottom - legendHeight - legend.margin_bottom : top + legend.margin_top;
  const lineWidth = (role: SeriesSpec['role']) =>
    (role === 'calc' ? style.line_width_pt.calc : role === 'diff' ? style.line_width_pt.diff : style.line_width_pt.line) * upp;
  const clipId = `clip-${graph.id}`;

  return (
    <svg
      viewBox={`0 0 ${style.page.width} ${style.page.height}`}
      width="100%"
      role="img"
      aria-label={graph.title}
      style={{display: 'block', background: '#fff', fontFamily: `${style.font_family}, Arial, sans-serif`}}>
      <defs>
        <clipPath id={clipId}>
          <rect x={left} y={top} width={right - left} height={bottom - top} />
        </clipPath>
      </defs>
      <rect width={style.page.width} height={style.page.height} fill="#fff" />

      <g clipPath={`url(#${clipId})`}>
        {series.map((item, index) =>
          item.role === 'obs' ? (
            <g key={index} fill="none" stroke={item.color} strokeWidth={upp}>
              {item.x.map((x, pointIndex) => (
                <circle key={pointIndex} cx={sx(x)} cy={sy(item.y[pointIndex])} r={(style.symbol_size_pt * upp) / 2} />
              ))}
            </g>
          ) : (
            <path key={index} d={paths[index] ?? ''} fill="none" stroke={item.color} strokeWidth={lineWidth(item.role)} strokeLinejoin="round" strokeLinecap="butt" />
          ),
        )}
      </g>

      <g stroke="#000" strokeWidth={axisWidth} fill="none" strokeLinecap="square">
        <rect x={left} y={top} width={right - left} height={bottom - top} />
        {xTicks.major.map((value) => (
          <line key={`xM${value}`} x1={sx(value)} x2={sx(value)} y1={bottom} y2={bottom + MAJOR_TICK} />
        ))}
        {xTicks.minor.map((value) => (
          <line key={`xm${value}`} x1={sx(value)} x2={sx(value)} y1={bottom} y2={bottom + MINOR_TICK} />
        ))}
        {yTicks.major.map((value) => (
          <line key={`yM${value}`} x1={left} x2={left - MAJOR_TICK} y1={sy(value)} y2={sy(value)} />
        ))}
        {yTicks.minor.map((value) => (
          <line key={`ym${value}`} x1={left} x2={left - MINOR_TICK} y1={sy(value)} y2={sy(value)} />
        ))}
      </g>

      <g fontSize={tickFont} fill="#000">
        {xTicks.major.map((value) => (
          <text key={`xl${value}`} x={sx(value)} y={bottom + MAJOR_TICK + LABEL_GAP} textAnchor="middle" dominantBaseline="hanging">
            {value.toFixed(xTicks.digits)}
          </text>
        ))}
        {yTicks.major.map((value, index) => (
          <text key={`yl${value}`} x={left - MAJOR_TICK - LABEL_GAP} y={sy(value)} textAnchor="end" dominantBaseline="central">
            {yLabels[index]}
          </text>
        ))}
      </g>

      <g fill="#000" fontSize={titleFont}>
        <text x={(left + right) / 2} y={xTitleY} textAnchor="middle" dominantBaseline="central">
          <Title title={graph.x_title} fontUnits={titleFont} />
        </text>
        <text transform={`translate(${yTitleX} ${(top + bottom) / 2}) rotate(-90)`} textAnchor="middle" dominantBaseline="central">
          <Title title={graph.y_title} fontUnits={titleFont} />
        </text>
      </g>

      {showLegend && (
        <g fontSize={legendFont} fill="#000">
          {entries.map((entry, index) => {
            const centerY = legendTop + (index + 0.5) * legend.row_height;
            return (
              <g key={index}>
                {entry.role === 'obs' ? (
                  <circle cx={legendLeft + 200} cy={centerY} r={(style.symbol_size_pt * upp) / 2} fill="none" stroke={entry.color} strokeWidth={upp} />
                ) : (
                  <line x1={legendLeft} x2={legendLeft + 400} y1={centerY} y2={centerY} stroke={entry.color} strokeWidth={lineWidth(entry.role)} />
                )}
                <text x={legendLeft + legend.line_sample_width} y={centerY} dominantBaseline="central">
                  {entry.label}
                </text>
              </g>
            );
          })}
        </g>
      )}
    </svg>
  );
}
