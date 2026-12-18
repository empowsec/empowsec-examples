// Posts the weekly EmpowSec summary to Slack.
//
//   EMPOWSEC_API_KEY=csk_... SLACK_WEBHOOK_URL=https://hooks.slack.com/... node dist/index.js [--dry-run]
//
// Copyright (c) 2026 EmpowSec Corporation. MIT License.
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { CompanyClient, EmpowSecError } from '@empowsec/api';
import { DEFAULT_APP_URL, DEFAULT_TITLE, buildMessage, collect, postToSlack } from './summary.js';

export interface MainDependencies {
  env?: Record<string, string | undefined>;
  client?: CompanyClient;
  fetch?: typeof fetch;
  out?: (line: string) => void;
  err?: (line: string) => void;
  today?: Date;
}

export async function main(argv: string[], deps: MainDependencies = {}): Promise<number> {
  const env = deps.env ?? process.env;
  const out = deps.out ?? ((line: string) => console.log(line));
  const err = deps.err ?? ((line: string) => console.error(line));

  const { values } = parseArgs({
    args: argv,
    options: {
      days: { type: 'string', default: '7' },
      'dry-run': { type: 'boolean', default: false },
      'include-top-users': { type: 'boolean', default: false },
    },
  });
  const days = Number(values.days);
  const dryRun = values['dry-run'] === true;
  const webhookUrl = env.SLACK_WEBHOOK_URL ?? '';
  if (!dryRun && webhookUrl === '') {
    err('Set SLACK_WEBHOOK_URL (or use --dry-run).');
    return 2;
  }

  let message;
  try {
    const client = deps.client ?? new CompanyClient({ env });
    const summary = await collect(client, days, deps.today);
    message = buildMessage(summary, {
      title: env.SUMMARY_TITLE ?? DEFAULT_TITLE,
      includeTopUsers: values['include-top-users'] === true,
      appUrl: env.EMPOWSEC_APP_URL ?? DEFAULT_APP_URL,
    });
  } catch (error) {
    if (error instanceof EmpowSecError) {
      err(`EmpowSec API error: ${error.message}`);
      return 1;
    }
    if (error instanceof RangeError) {
      err(error.message);
      return 2;
    }
    throw error;
  }

  if (dryRun) {
    out(JSON.stringify(message, null, 2));
    return 0;
  }
  try {
    const status = await postToSlack(webhookUrl, message, deps.fetch);
    out(`Posted the summary (HTTP ${status}).`);
    return 0;
  } catch (error) {
    err(error instanceof Error ? error.message : 'Could not post to Slack');
    return 1;
  }
}

if (process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = await main(process.argv.slice(2));
}
