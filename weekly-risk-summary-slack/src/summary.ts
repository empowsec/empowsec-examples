// Builds the weekly EmpowSec summary as a Slack Block Kit message.
//
// Copyright (c) 2026 EmpowSec Corporation. MIT License.
import type { CompanyClient, CompanyPhishingReport, CompanyTrainingReport, RiskScoreReport } from '@empowsec/api';

export const DEFAULT_TITLE = 'EmpowSec weekly security awareness summary';
export const DEFAULT_APP_URL = 'https://app.empowsec.com';

export interface WeeklySummary {
  start: string;
  end: string;
  risk: RiskScoreReport;
  phishing: CompanyPhishingReport;
  training: CompanyTrainingReport;
}

export interface MessageOptions {
  title?: string;
  includeTopUsers?: boolean;
  appUrl?: string;
}

/** A Slack Block Kit block (only the shapes this recipe uses). */
export type Block = Record<string, unknown>;

export interface SlackMessage {
  text: string;
  blocks: Block[];
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** The last `days` days including today, as YYYY-MM-DD in UTC (`end_date` is inclusive in the API). */
export function dateRange(days: number, today: Date = new Date()): { start: string; end: string } {
  if (!Number.isInteger(days) || days < 1) {
    throw new RangeError('days must be a whole number of at least 1');
  }
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  const start = new Date(end.getTime() - (days - 1) * DAY_MS);
  return { start: start.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) };
}

/** Fetches the three reports (three requests, scope `reports:read`). */
export async function collect(client: CompanyClient, days = 7, today: Date = new Date()): Promise<WeeklySummary> {
  const { start, end } = dateRange(days, today);
  const [risk, phishing, training] = await Promise.all([
    client.reports.riskScores(),
    client.reports.phishing({ start_date: start, end_date: end }),
    client.reports.training({ start_date: start, end_date: end }),
  ]);
  return { start, end, risk: risk.data, phishing: phishing.data, training: training.data };
}

/** Escapes the three characters Slack mrkdwn treats as control characters. */
export function escapeMrkdwn(text: string): string {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

const percent = (value: number): string => `${value.toFixed(1)} %`;

function fields(title: string, pairs: Array<[string, string]>): Block {
  return {
    type: 'section',
    text: { type: 'mrkdwn', text: `*${title}*` },
    fields: pairs.slice(0, 10).map(([label, value]) => ({
      type: 'mrkdwn',
      text: `*${escapeMrkdwn(label)}*\n${escapeMrkdwn(value)}`,
    })),
  };
}

function note(text: string): Block {
  return { type: 'context', elements: [{ type: 'mrkdwn', text: escapeMrkdwn(text) }] };
}

export function buildMessage(summary: WeeklySummary, options: MessageOptions = {}): SlackMessage {
  const title = options.title ?? DEFAULT_TITLE;
  const risk = summary.risk.summary;
  const phishing = summary.phishing.summary;
  const training = summary.training.summary;

  const blocks: Block[] = [
    { type: 'header', text: { type: 'plain_text', text: title.slice(0, 150) } },
    note(`${summary.start} to ${summary.end} (UTC)`),
    fields('Human risk', [
      ['Members scored', String(risk.total_users)],
      ['Average risk score', `${risk.average_risk_score.toFixed(1)} / 100`],
      ['Low (0-25)', String(risk.distribution.low)],
      ['Medium (26-50)', String(risk.distribution.medium)],
      ['High (51-75)', String(risk.distribution.high)],
      ['Critical (76-100)', String(risk.distribution.critical)],
    ]),
  ];

  const departments = [...summary.risk.by_department]
    .sort((a, b) => b.average_risk_score - a.average_risk_score)
    .slice(0, 3);
  if (departments.length > 0) {
    blocks.push(
      fields(
        'Departments with the highest average risk',
        departments.map((row) => [row.department, `${row.average_risk_score.toFixed(1)} (${row.user_count} members)`]),
      ),
    );
  }

  if (options.includeTopUsers && summary.risk.top_risk_users.length > 0) {
    blocks.push(
      fields(
        'Members with the highest risk scores',
        summary.risk.top_risk_users.slice(0, 5).map((row) => [row.name, String(row.risk_score)]),
      ),
    );
  }

  blocks.push({ type: 'divider' });
  if (phishing.total_campaigns === 0) {
    blocks.push(fields('Phishing simulations (e-mail)', [['Campaigns', '0']]));
    blocks.push(note('No e-mail campaigns were created in this period.'));
  } else {
    blocks.push(
      fields('Phishing simulations (e-mail)', [
        ['Campaigns', String(phishing.total_campaigns)],
        ['E-mails sent', String(phishing.total_emails_sent)],
        ['Click rate', percent(phishing.click_rate)],
        ['Report rate', percent(phishing.report_rate)],
      ]),
    );
    blocks.push(note('Campaigns created in this period; rates are over e-mails actually sent.'));
  }

  if (training.total_assignments === 0) {
    blocks.push(fields('Training', [['Assignments', '0']]));
    blocks.push(note('No training was assigned in this period.'));
  } else {
    blocks.push(
      fields('Training', [
        ['Assignments', String(training.total_assignments)],
        ['Completed', String(training.completed)],
        ['Completion rate', percent(training.completion_rate)],
        ['Overdue now', String(training.overdue)],
      ]),
    );
    blocks.push(note('Assignments created in this period.'));
  }

  blocks.push({
    type: 'actions',
    elements: [
      {
        type: 'button',
        text: { type: 'plain_text', text: 'Open EmpowSec' },
        url: options.appUrl ?? DEFAULT_APP_URL,
      },
    ],
  });

  // `text` is the notification and screen-reader fallback.
  const text =
    `${title}: average risk score ${risk.average_risk_score.toFixed(1)}, ` +
    `phishing click rate ${percent(phishing.click_rate)}, training completion ${percent(training.completion_rate)}`;
  return { text, blocks };
}

/** POSTs the message to a Slack incoming webhook. The URL is a secret: errors never contain it. */
export async function postToSlack(
  webhookUrl: string,
  message: SlackMessage,
  fetchImpl: typeof fetch = fetch,
): Promise<number> {
  if (!webhookUrl.startsWith('https://')) {
    throw new Error('SLACK_WEBHOOK_URL must start with https://');
  }
  let response: Response;
  try {
    response = await fetchImpl(webhookUrl, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(message),
      redirect: 'error',
      signal: AbortSignal.timeout(30_000),
    });
  } catch (error) {
    throw new Error(`Could not reach Slack (${error instanceof Error ? error.name : 'error'})`);
  }
  if (!response.ok) {
    // Slack answers with a short reason such as "invalid_blocks" or "no_service".
    const reason = (await response.text()).slice(0, 100);
    throw new Error(`Slack webhook answered HTTP ${response.status}: ${reason}`);
  }
  return response.status;
}
