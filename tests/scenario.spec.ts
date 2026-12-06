import { test, expect, type Page } from '@playwright/test';

async function productUrls(page: Page): Promise<string[]> {
  const links = page.locator('#js-product-list .product-miniature .product-title a');
  await expect(links.first()).toBeVisible();
  const urls: string[] = [];
  for (const link of await links.all()) {
    urls.push((await link.getAttribute('href')) as string);
  }
  return urls;
}

async function readProduct(page: Page): Promise<{ name: string; stock: number }> {
  const name = ((await page.getByRole('heading', { level: 1 }).textContent()) ?? '').trim();
  const stockElement = page.locator('.product-quantities [data-stock]');
  if ((await stockElement.count()) === 0) {
    return { name, stock: 0 };
  }
  return { name, stock: Number(await stockElement.getAttribute('data-stock')) };
}

async function addToCart(
  page: Page,
  name: string,
  quantity: number,
  cart: Record<string, number>,
) {
  await page.getByRole('spinbutton', { name: 'Ilość' }).fill(String(quantity));
  await page.getByRole('button', { name: 'Dodaj do koszyka' }).click();
  cart[name] = (cart[name] ?? 0) + quantity;

  const modal = page.locator('#blockcart-modal');
  await expect(modal.getByText('Produkt dodany poprawnie do Twojego koszyka')).toBeVisible();
  await expect(modal.locator('.product-name')).toHaveText(name);
  await expect(modal.locator('.product-quantity strong')).toHaveText(String(cart[name]));
}

test('W4 shopping scenario', async ({ page }) => {
  const cart: Record<string, number> = {};

  await test.step('Open the home page', async () => {
    await page.goto('/');
    await expect(page).toHaveURL(/^https:\/\//);
    await expect(page.locator('#_desktop_logo img.logo')).toBeVisible();
  });

  await test.step('Add products from two categories to the cart', async () => {
    for (const category of ['Batony', 'Mini batoniki']) {
      await page.goto('/index.php?controller=sitemap');
      await page.locator('#main').getByRole('link', { name: category, exact: true }).click();
      await expect(page.getByRole('heading', { level: 1, name: category })).toBeVisible();

      const urls = await productUrls(page);
      let added = 0;
      for (const url of urls) {
        if (added === 5) {
          break;
        }
        await page.goto(url);
        const { name, stock } = await readProduct(page);
        const quantity = (added % 2) + 1;
        if (cart[name] !== undefined || stock < quantity) {
          continue;
        }
        await addToCart(page, name, quantity, cart);
        added++;
      }
      expect(added).toBe(5);
    }
    expect(Object.keys(cart)).toHaveLength(10);
  });

  await test.step('Search for a product and add a random result to the cart', async () => {
    await page.goto('/');
    await page.getByRole('textbox', { name: 'Szukaj' }).fill('baton');
    await page.getByRole('textbox', { name: 'Szukaj' }).press('Enter');

    const results = page.locator('#js-product-list .product-miniature');
    await expect(results.first()).toBeVisible();
    expect(await results.count()).toBeGreaterThan(0);

    const urls = await productUrls(page);
    const start = Math.floor(Math.random() * urls.length);
    let added = false;
    for (let i = 0; i < urls.length && !added; i++) {
      await page.goto(urls[(start + i) % urls.length]);
      const { name, stock } = await readProduct(page);
      if (stock - (cart[name] ?? 0) < 1) {
        continue;
      }
      await addToCart(page, name, 1, cart);
      added = true;
    }
    expect(added).toBe(true);
  });

  await test.step('Check the cart contents', async () => {
    await page.goto('/index.php?controller=cart&action=show');
    const lines = page.locator('.cart-item');
    await expect(lines.first()).toBeVisible();

    const actualCart: Record<string, number> = {};
    for (const line of await lines.all()) {
      const name = ((await line.locator('.product-line-info a.label').textContent()) ?? '').trim();
      const quantity = Number(
        await line.locator('input.js-cart-line-product-quantity').inputValue(),
      );
      actualCart[name] = (actualCart[name] ?? 0) + quantity;
    }
    expect(actualCart).toEqual(cart);
  });
});
