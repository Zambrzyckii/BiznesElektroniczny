import { test, expect } from '@playwright/test';

// W3 metrics: the instructor's crawler visits at least 200 pages and expects no 4xx/5xx
// (except deliberate 404s), and the customer interface must be in Polish without installer texts.

const MAX_PAGES = Number(process.env.CRAWL_MAX_PAGES ?? 250);
const MAX_REQUESTS = Number(process.env.CRAWL_MAX ?? 2500);
const MIN_PAGES = 200;
// Links that change state or depend on a session are not crawled.
const SKIP = /(mylogout|logout|[?&]add=|[?&]delete=|[?&]action=|[?&]token=|controller=cart|\/koszyk|[?&]order=|mailto:|tel:|javascript:)/i;
const ENGLISH = /> *(Products|Our company|Sample|Lorem ipsum|Our stores|Legal Notice|Secure payment|Security policy|Delivery policy|Return policy|The personal data you provide)\b/g;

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
    // Login links carry the current page in "back", which would make every page a new login URL.
    url.searchParams.delete('back');
    if (url.origin === origin) {
      found.push(url.toString());
    }
  }
  return found;
}

test('crawler finds no HTTP errors and no installer texts on 200+ pages', async ({ request, baseURL }) => {
  const origin = new URL(baseURL ?? 'https://localhost').origin;
  // The registration page shows the ps_dataprivacy consent text, so the crawl starts there too.
  const queue = [`${origin}/`, `${origin}/index.php?controller=registration`];
  const seen = new Set<string>(queue);
  // Pages are counted by their final address, so a link that redirects to a page already visited is not counted twice.
  const pages = new Set<string>();
  const errors: string[] = [];
  const english: string[] = [];
  let assets = 0;
  let requests = 0;

  while (queue.length > 0 && pages.size < MAX_PAGES && requests < MAX_REQUESTS) {
    const url = queue.shift() as string;
    requests += 1;
    const response = await request.get(url, { failOnStatusCode: false, maxRedirects: 5 });
    if (response.status() >= 400) {
      errors.push(`${response.status()} ${url}`);
      continue;
    }
    if (!(response.headers()['content-type'] ?? '').includes('text/html')) {
      assets += 1;
      continue;
    }
    const finalUrl = response.url();
    if (pages.has(finalUrl)) {
      continue;
    }
    pages.add(finalUrl);
    const html = await response.text();
    for (const phrase of new Set(Array.from(html.matchAll(ENGLISH), (match) => match[1]))) {
      english.push(`"${phrase}" on ${finalUrl}`);
    }
    for (const link of linksIn(html, finalUrl, origin)) {
      if (!seen.has(link)) {
        seen.add(link);
        queue.push(link);
      }
    }
  }

  console.log(`Visited ${pages.size} unique HTML pages and ${assets} assets (${requests} requests), ${errors.length} errors.`);
  expect(errors, errors.join('\n')).toEqual([]);
  expect(english, english.join('\n')).toEqual([]);
  expect(pages.size).toBeGreaterThanOrEqual(MIN_PAGES);
});
