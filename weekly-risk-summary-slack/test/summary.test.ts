// Offline tests: the EmpowSec API and Slack are answered by a fake fetch built from the examples
// in ../spec/empowsec-api.yaml.
//
// Copyright (c) 2026 EmpowSec Corporation. MIT License.
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { parse } from 'yaml';
import { CompanyClient } from '@empowsec/api';
import { main } from '../src/index.js';
import { buildMessage, collect, dateRange, escapeMrkdwn, postToSlack, type SlackMessage } from '../src/summary.js';

const BASE_URL = 'https://api.empowsec.test';
const WEBHOOK = 'https://hooks.slack.com/services/test-only/SECRETPART';
const TODAY = new Date('2026-12-18T10:00:00Z');

type Json = Record<string, any>;

const spec = parse(readFileSync(fileURLToPath(new URL('../../spec/empowsec-api.yaml', import.meta.url)), 'utf8')) as Json;

function example(path: string): Json {
  const response = spec.paths[path].get.responses['200'];
  const first = Object.values(response.content['application/json'].examples as Json)[0] as Json;
  return structuredClone(first.value) as Json;
}

interface Recorded {
  url: string;
  method: string;
  body: string | undefined;
}

function fakeFetch(overrides: Record<string, Json> = {}, slackStatus = 200) {
  const calls: Recorded[] = [];
  const impl = async (input: string | URL | Request, init?: RequestInit): Promise<Response> => {
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url);
    calls.push({ url: url.href, method: init?.method ?? 'GET', body: init?.body as string | undefined });
    if (url.href.startsWith(WEBHOOK)) {
      return new Response(slackStatus === 200 ? 'ok' : 'invalid_blocks', { status: slackStatus });
    }
    if (url.origin !== BASE_URL || spec.paths[url.pathname] === undefined) {
      throw new Error(`unexpected request ${url.href}`);
    }
    const body = overrides[url.pathname] ?? example(url.pathname);
    return new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  return { impl: impl as typeof fetch, calls };
}

function client(fetchImpl: typeof fetch): CompanyClient {
  return new CompanyClient({ apiKey: 'csk_test_EXAMPLE', baseUrl: BASE_URL, fetch: fetchImpl, env: false, maxRetries: 0 });
}

function fieldTexts(message: SlackMessage): string[] {
  return message.blocks.flatMap((block) => ((block.fields as Array<{ text: string }> | undefined) ?? []).map((f) => f.text));
}

describe('dateRange', () => {
  it('covers the last seven days including today', () => {
    expect(dateRange(7, TODAY)).toEqual({ start: '2026-12-12', end: '2026-12-18' });
    expect(() => dateRange(0, TODAY)).toThrow(RangeError);
  });
});

describe('collect and buildMessage', () => {
  it('asks for the date range and shows the report figures', async () => {
    const fake = fakeFetch();
    const summary = await collect(client(fake.impl), 7, TODAY);
    const phishingCall = fake.calls.find((c) => c.url.includes('/reports/phishing'));
    expect(phishingCall?.url).toContain('start_date=2026-12-12');
    expect(phishingCall?.url).toContain('end_date=2026-12-18');

    const message = buildMessage(summary);
    const fields = fieldTexts(message);
    expect(fields).toContain('*Members scored*\n47');
    expect(fields).toContain('*Average risk score*\n31.4 / 100');
    expect(fields).toContain('*Sales*\n38.5 (12 members)');
    expect(fields).toContain('*Click rate*\n7.4 %');
    expect(fields).toContain('*Completion rate*\n75.0 %');
    expect(fields).toContain('*Overdue now*\n6');
    expect(message.text).toContain('average risk score 31.4');
    expect(message.blocks[0]).toEqual({
      type: 'header',
      text: { type: 'plain_text', text: 'EmpowSec weekly security awareness summary' },
    });
  });

  it('lists names only when asked for', async () => {
    const summary = await collect(client(fakeFetch().impl), 7, TODAY);
    expect(JSON.stringify(buildMessage(summary))).not.toContain('John Roe');
    const withNames = JSON.stringify(buildMessage(summary, { includeTopUsers: true }));
    expect(withNames).toContain('John Roe');
    expect(withNames).not.toContain('john.roe@');
  });

  it('says so when nothing happened in the period', async () => {
    const phishing = example('/api/v1/company/reports/phishing');
    phishing.data.summary.total_campaigns = 0;
    const training = example('/api/v1/company/reports/training');
    training.data.summary.total_assignments = 0;
    const fake = fakeFetch({
      '/api/v1/company/reports/phishing': phishing,
      '/api/v1/company/reports/training': training,
    });
    const text = JSON.stringify(buildMessage(await collect(client(fake.impl), 7, TODAY)));
    expect(text).toContain('No e-mail campaigns were created in this period.');
    expect(text).toContain('No training was assigned in this period.');
  });

  it('escapes Slack control characters in names', () => {
    expect(escapeMrkdwn('R&D <Lab>')).toBe('R&amp;D &lt;Lab&gt;');
  });
});

describe('postToSlack', () => {
  it('posts JSON and keeps the webhook URL out of errors', async () => {
    const ok = fakeFetch();
    expect(await postToSlack(WEBHOOK, { text: 'hi', blocks: [] }, ok.impl)).toBe(200);
    expect(JSON.parse(ok.calls[0]?.body ?? '{}')).toEqual({ text: 'hi', blocks: [] });

    const failing = fakeFetch({}, 400);
    const error = await postToSlack(WEBHOOK, { text: 'hi', blocks: [] }, failing.impl).catch((e: Error) => e);
    expect(String(error)).toContain('HTTP 400: invalid_blocks');
    expect(String(error)).not.toContain('SECRETPART');

    await expect(postToSlack('http://example.com/hook', { text: '', blocks: [] })).rejects.toThrow('https://');
  });
});

describe('main', () => {
  it('prints the message on --dry-run and posts nothing', async () => {
    const fake = fakeFetch();
    const lines: string[] = [];
    const code = await main(['--dry-run'], {
      env: {},
      client: client(fake.impl),
      fetch: fake.impl,
      out: (l) => lines.push(l),
      today: TODAY,
    });
    expect(code).toBe(0);
    expect(JSON.parse(lines[0] ?? '{}').blocks.length).toBeGreaterThan(3);
    expect(fake.calls.some((c) => c.url.startsWith(WEBHOOK))).toBe(false);
  });

  it('posts to the webhook', async () => {
    const fake = fakeFetch();
    const lines: string[] = [];
    const code = await main([], {
      env: { SLACK_WEBHOOK_URL: WEBHOOK },
      client: client(fake.impl),
      fetch: fake.impl,
      out: (l) => lines.push(l),
      today: TODAY,
    });
    expect(code).toBe(0);
    expect(fake.calls.filter((c) => c.url.startsWith(WEBHOOK) && c.method === 'POST')).toHaveLength(1);
    expect(lines.join('\n')).not.toContain('SECRETPART');
  });

  it('needs a webhook URL', async () => {
    const errors: string[] = [];
    expect(await main([], { env: {}, err: (l) => errors.push(l) })).toBe(2);
    expect(errors[0]).toContain('SLACK_WEBHOOK_URL');
  });

  it('reports API errors', async () => {
    const denied = (async () =>
      new Response(JSON.stringify({ error: { code: 'FORBIDDEN', message: 'Missing required scope: reports:read' } }), {
        status: 403,
        headers: { 'content-type': 'application/json' },
      })) as typeof fetch;
    const errors: string[] = [];
    const code = await main(['--dry-run'], { env: {}, client: client(denied), err: (l) => errors.push(l) });
    expect(code).toBe(1);
    expect(errors[0]).toContain('EmpowSec API error');
  });
});

describe('sample output', () => {
  it('matches sample-output/slack-message.json (UPDATE_SAMPLES=1 rewrites it)', async () => {
    const message = buildMessage(await collect(client(fakeFetch().impl), 7, TODAY));
    const produced = `${JSON.stringify(message, null, 2)}\n`;
    const sample = new URL('../sample-output/slack-message.json', import.meta.url);
    if (process.env.UPDATE_SAMPLES === '1') {
      mkdirSync(new URL('../sample-output/', import.meta.url), { recursive: true });
      writeFileSync(sample, produced);
    }
    expect(readFileSync(sample, 'utf8').replace(/\r\n/g, '\n')).toBe(produced);
  });
});
