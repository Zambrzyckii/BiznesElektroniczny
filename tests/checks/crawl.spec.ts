import { test, expect } from '@playwright/test';

// W3 metrics: the instructor's crawler visits at least 200 pages and expects no 4xx/5xx
// (except deliberate 404s), and the customer interface must be in Polish without installer texts.

const MAX_URLS = Number(process.env.CRAWL_MAX ?? 400);
const MIN_URLS = 200;
// Links that change state or depend on a session are not crawled.
const SKIP = /(mylogout|logout|[?&]add=|[?&]delete=|[?&]action=|[?&]token=|controller=cart|\/koszyk|[?&]order=|mailto:|tel:|javascript:)/i;
const ENGLISH = /> *(Products|Our company|Sample|Lorem ipsum|Our stores|Legal Notice|Secure payment)\b/;

function linksIn(html: string, base: string, origin: string): string[] {
  const found: string[] = [];
  // Only real attributes: "\s" before the name skips Vue bindings such as :href="prestashop.urls..."
  // (blockwishlist), whose value is JavaScript, not a URL.
  for (const match of html.matchAll(/\s(?:href|src)="([^"#]+)/g)) {
    const raw = match[1].replace(/&amp;/g, '&');
    if (SKIP.test(raw)) {
      continue;
    }
    let url: URL;
    try {
      url = new URL(raw, base);
    } catch {
      continue;
    }
    if (url.origin === origin) {
      found.push(url.toString());
    }
  }
  return found;
}

test('crawler finds no HTTP errors and no installer texts on 200+ pages', async ({ request, baseURL }) => {
  const origin = new URL(baseURL ?? 'https://localhost').origin;
  const queue = [`${origin}/`];
  const seen = new Set<string>(queue);
  const errors: string[] = [];
  const english: string[] = [];
  let visited = 0;

  while (queue.length > 0 && visited < MAX_URLS) {
    const url = queue.shift() as string;
    visited += 1;
    const response = await request.get(url, { failOnStatusCode: false, maxRedirects: 5 });
    if (response.status() >= 400) {
      errors.push(`${response.status()} ${url}`);
      continue;
    }
    if (!(response.headers()['content-type'] ?? '').includes('text/html')) {
      continue;
    }
    const html = await response.text();
    const phrase = html.match(ENGLISH);
    if (phrase) {
      english.push(`"${phrase[1]}" on ${url}`);
    }
    for (const link of linksIn(html, url, origin)) {
      if (!seen.has(link)) {
        seen.add(link);
        queue.push(link);
      }
    }
  }

  console.log(`Visited ${visited} unique URLs (pages and assets), ${errors.length} errors.`);
  expect(errors, errors.join('\n')).toEqual([]);
  expect(english, english.join('\n')).toEqual([]);
  expect(visited).toBeGreaterThanOrEqual(MIN_URLS);
});
