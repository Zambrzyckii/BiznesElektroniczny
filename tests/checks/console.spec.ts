import { test, expect, type Page } from '@playwright/test';

// W3 metric: no JavaScript errors in the console on the home, category, product and cart pages.

function collectErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('console', (message) => {
    if (message.type() === 'error') {
      errors.push(`console: ${message.text()}`);
    }
  });
  page.on('pageerror', (error) => errors.push(`pageerror: ${error.message}`));
  page.on('requestfailed', (request) => {
    const reason = request.failure()?.errorText ?? '';
    if (reason !== 'net::ERR_ABORTED') {
      errors.push(`requestfailed: ${request.url()} ${reason}`);
    }
  });
  return errors;
}

async function acceptCookies(page: Page): Promise<void> {
  const accept = page.locator('#cookie-notice-accept');
  if (await accept.isVisible()) {
    await accept.click();
  }
}

test('home, category, product and cart pages have no JavaScript errors', async ({ page }) => {
  const errors = collectErrors(page);

  await test.step('home page', async () => {
    await page.goto('/');
    await page.waitForLoadState('load');
    await acceptCookies(page);
  });

  // The category is reached through the breadcrumb of a product, not the top menu,
  // so a broken menu does not hide JavaScript errors on the other pages (the menu is checked by verify.sh).
  let categoryUrl = '';

  await test.step('product page', async () => {
    // Search through the search box like a customer (a direct index.php?controller=search URL
    // is redirected to /szukaj without the phrase).
    const search = page.getByRole('textbox', { name: 'Szukaj' }).first();
    await search.fill('baton');
    await search.press('Enter');
    await page.waitForURL(/\/szukaj|controller=search/);
    // Only the result list: the home page also shows product miniatures (featured products).
    const results = page.locator('#js-product-list .product-miniature');
    await expect(results.first()).toBeVisible();
    const links: string[] = [];
    for (const result of (await results.all()).slice(0, 10)) {
      links.push((await result.locator('a').first().getAttribute('href')) ?? '');
    }
    // The first result may be sold out, so take the first one that can be added to the cart.
    let inStock = false;
    for (const link of links.filter((href) => href !== '')) {
      await page.goto(link);
      await page.waitForLoadState('load');
      if (await page.locator('[data-button-action="add-to-cart"]').isEnabled()) {
        inStock = true;
        break;
      }
    }
    expect(inStock, 'none of the first 10 results for "baton" can be added to the cart').toBe(true);
    categoryUrl = (await page.locator('.breadcrumb li a').last().getAttribute('href')) ?? '';
    expect(categoryUrl, 'breadcrumb has no category link').not.toBe('');
  });

  await test.step('cart page with a product', async () => {
    await page.locator('[data-button-action="add-to-cart"]').click();
    await expect(page.locator('#blockcart-modal')).toBeVisible();
    await page.goto('/index.php?controller=cart&action=show');
    await expect(page.locator('.cart-grid .cart-item').first()).toBeVisible();
    await page.waitForLoadState('load');
  });

  await test.step('category page', async () => {
    await page.goto(categoryUrl);
    await expect(page.locator('#js-product-list')).toBeVisible();
    await page.waitForLoadState('load');
  });

  expect(errors, errors.join('\n')).toEqual([]);
});
