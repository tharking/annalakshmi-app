import type { HoursReport } from '../api/types';

/** Quote a cell, and stop spreadsheets running it as a formula. */
const cell = (value: unknown) => {
  const text = String(value);
  const safe = /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
  return `"${safe.replace(/"/g, '""')}"`;
};

export function hoursCsv(report: HoursReport): string {
  const rows: unknown[][] = [['Name', 'Date', 'Hours', 'Type', 'Description']];
  report.people.forEach((p) => {
    p.entries.forEach((e) => rows.push([p.name, e.date, Number(e.hours), e.source, e.description]));
    rows.push([p.name, `Total ${report.year}`, Number(p.total), '', '']);
  });
  return rows.map((r) => r.map(cell).join(',')).join('\n');
}
