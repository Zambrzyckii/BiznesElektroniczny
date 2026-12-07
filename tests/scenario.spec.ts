import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { test, expect, type Page } from '@playwright/test';

let jsErrors: string[] = [];

test.beforeEach(({ page }) => {
  jsErrors = [];
  page.on('pageerror', (error) => {
    jsErrors.push(`pageerror (${page.url()}): ${error.message}`);
  });
  page.on('console', (message) => {
    if (message.type() === 'error') {
      jsErrors.push(`console (${page.url()}): ${message.text()}`);
    }
  });
});

test.afterEach(() => {
  expect(jsErrors, jsErrors.join('\n')).toEqual([]);
});

async function dismissCookieNotice(page: Page): Promise<void> {
  const acceptButton = page.locator('#cookie-notice-accept');
  if (await acceptButton.isVisible()) {
    await acceptButton.click();
    await expect(page.locator('#cookie-notice')).toBeHidden();
  }
}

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
  const addButton = page.getByRole('button', { name: 'Dodaj do koszyka' });
  const stockElement = page.locator('.product-quantities [data-stock]');
  if (
    (await stockElement.count()) === 0 ||
    (await addButton.count()) === 0 ||
    !(await addButton.isEnabled())
  ) {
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

async function readCart(page: Page): Promise<Record<string, number>> {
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
  return actualCart;
}

test('W4 shopping scenario', async ({ page }, testInfo) => {
  const cart: Record<string, number> = {};
  let orderReference = '';

  await test.step('Open the home page', async () => {
    await page.goto('/');
    await expect(page).toHaveURL(/^https:\/\//);
    await expect(page.locator('#_desktop_logo img.logo')).toBeVisible();
    await dismissCookieNotice(page);
  });

  await test.step('Add products from two categories to the cart', async () => {
    for (const category of ['Batony', 'Mini batoniki']) {
      await page.goto('/index.php?controller=sitemap');
      await page.locator('#main').getByRole('link', { name: category, exact: true }).click();
      await expect(page.getByRole('heading', { level: 1, name: category })).toBeVisible();

      let added = 0;
      const visitedPages = new Set<string>();
      let nextCategoryPage: string | null = page.url();

      while (added < 5 && nextCategoryPage !== null && !visitedPages.has(nextCategoryPage)) {
        visitedPages.add(nextCategoryPage);
        if (page.url() !== nextCategoryPage) {
          await page.goto(nextCategoryPage);
        }

        const urls = await productUrls(page);
        const nextLink = page.locator('nav.pagination a.next:not(.disabled)');
        const rawNextHref =
          (await nextLink.count()) > 0 ? await nextLink.first().getAttribute('href') : null;
        nextCategoryPage =
          rawNextHref && !rawNextHref.startsWith('#') && !rawNextHref.startsWith('javascript:')
            ? rawNextHref
            : null;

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
      }
      expect(added).toBe(5);
    }
    expect(Object.keys(cart)).toHaveLength(10);
  });

  await test.step('Search for a product and add a random result to the cart', async () => {
    await page.goto('/');
    const searchInput = page.getByRole('textbox', { name: 'Szukaj' }).first();
    await searchInput.fill('baton');
    await searchInput.press('Enter');
    await expect(page).toHaveURL(/\/szukaj|controller=search/);

    const results = page.locator('#js-product-list .product-miniature');
    await expect(results.first()).toBeVisible();

    const urls = await productUrls(page);
    expect(urls.length).toBeGreaterThan(0);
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
    expect(await readCart(page)).toEqual(cart);
  });

  await test.step('Remove three products from the cart', async () => {
    const namesToRemove = Object.keys(cart).slice(0, 3);
    expect(namesToRemove).toHaveLength(3);

    for (const name of namesToRemove) {
      const item = page.locator('.cart-item').filter({
        has: page.locator('.product-line-info').getByRole('link', { name, exact: true }),
      });
      await expect(item).toHaveCount(1);
      await item.locator('a.remove-from-cart').click();
      delete cart[name];
      await expect(item).toHaveCount(0);
      await expect(page.locator('.cart-item')).toHaveCount(Object.keys(cart).length);
    }

    expect(await readCart(page)).toEqual(cart);
  });

  await test.step('Register a new customer account', async () => {
    const firstName = 'Jan';
    const lastName = 'Testowy';
    const email = `e2e-${Date.now()}-${randomUUID().slice(0, 8)}@example.com`;
    const password = 'TestPassword2026!';

    await page.goto('/index.php?controller=registration');
    const form = page.locator('#customer-form');
    await expect(form).toBeVisible();

    await form.locator('input[name="firstname"]').fill(firstName);
    await form.locator('input[name="lastname"]').fill(lastName);
    await form.locator('input[name="email"]').fill(email);
    await form.locator('input[name="password"]').fill(password);

    const requiredCheckboxes = form.locator('input[type="checkbox"][required]');
    for (const checkbox of await requiredCheckboxes.all()) {
      await checkbox.check();
    }

    const logoutLink = page.locator('#_desktop_user_info a.logout');
    const registrationErrors = page.locator(
      '#notifications .alert-danger:visible, #customer-form .alert-danger:visible',
    );
    await form.locator('button[data-link-action="save-customer"]').click();

    await expect(logoutLink.or(registrationErrors).first()).toBeVisible({ timeout: 15_000 });
    await expect(registrationErrors).toHaveText([]);
    await expect(form).toHaveCount(0);
    await expect(logoutLink).toBeVisible();
    await expect(page.locator('#_desktop_user_info a.account')).toContainText(
      `${firstName} ${lastName}`,
    );

    await page.goto('/index.php?controller=cart&action=show');
    expect(await readCart(page)).toEqual(cart);
  });

  await test.step('Proceed to checkout and fill the delivery address', async () => {
    await page.locator('.cart-detailed-actions a.btn-primary').click();

    const addressStep = page.locator('#checkout-addresses-step');
    const addressForm = addressStep.locator('form');
    await expect(addressStep).toBeVisible();
    await expect(addressForm).toBeVisible();
    await expect(addressForm.locator('select[name="id_country"]')).toHaveValue('14');

    await addressForm.locator('input[name="address1"]').fill('ul. Testowa 10');
    await addressForm.locator('input[name="postcode"]').fill('00-001');
    await addressForm.locator('input[name="city"]').fill('Warszawa');

    const deliveryConfirmButton = page.locator(
      '#checkout-delivery-step button[name="confirmDeliveryOption"]',
    );
    const addressErrors = page.locator(
      '#notifications .alert-danger:visible, #checkout-addresses-step .alert-danger:visible',
    );
    await addressStep.locator('button[name="confirm-addresses"]').click();
    await expect(deliveryConfirmButton.or(addressErrors).first()).toBeVisible({ timeout: 15_000 });
    await expect(addressErrors).toHaveText([]);
    await expect(deliveryConfirmButton).toBeVisible();
  });

  const carrierName = 'Kurier ekspresowy';

  await test.step('Select a delivery carrier', async () => {
    const deliveryStep = page.locator('#checkout-delivery-step');
    const carrierOption = deliveryStep.locator('.delivery-option').filter({
      has: page.locator('.carrier-name', {
        hasText: new RegExp(`^\\s*${carrierName}\\s*$`),
      }),
    });
    await expect(carrierOption).toHaveCount(1);
    await expect(carrierOption).toBeVisible();

    const carrierRadio = carrierOption.locator('input[type="radio"]');
    await carrierRadio.check();
    await expect(carrierRadio).toBeChecked();

    const paymentOptions = page.locator('#checkout-payment-step .payment-options');
    const deliveryErrors = page.locator(
      '#notifications .alert-danger:visible, #checkout-delivery-step .alert-danger:visible',
    );
    await deliveryStep.locator('button[name="confirmDeliveryOption"]').click();
    await expect(paymentOptions.or(deliveryErrors).first()).toBeVisible({ timeout: 15_000 });
    await expect(deliveryErrors).toHaveText([]);
    await expect(paymentOptions).toBeVisible();
  });

  await test.step('Pay with cash on delivery and confirm the order', async () => {
    const paymentStep = page.locator('#checkout-payment-step');
    const codRadio = paymentStep.locator(
      'input[name="payment-option"][data-module-name="ps_cashondelivery"]',
    );
    await expect(codRadio).toHaveCount(1);
    await codRadio.check();
    await expect(codRadio).toBeChecked();

    const termsCheckboxes = page.locator('#conditions-to-approve input[type="checkbox"]');
    for (const checkbox of await termsCheckboxes.all()) {
      await checkbox.check();
      await expect(checkbox).toBeChecked();
    }

    const submitButton = page.locator('#payment-confirmation button[type="submit"]');
    await expect(submitButton).toBeEnabled();
    await submitButton.click();

    await expect(page).toHaveURL(/potwierdzenie-zamowienia|controller=order-confirmation/, {
      timeout: 30_000,
    });
    await expect(page.locator('#content-hook_order_confirmation')).toBeVisible();
    await expect(page.locator('#order-details')).toBeVisible();
    await expect(page.locator('.alert-danger')).toHaveCount(0);

    const referenceText = (await page.locator('#order-reference-value').textContent()) ?? '';
    orderReference = referenceText.match(/\b[A-Z]{9}\b/)?.[0] ?? '';
    expect(orderReference, `Unexpected order reference text: ${referenceText}`).toMatch(
      /^[A-Z]{9}$/,
    );
    await expect(page.locator('#order-details')).toContainText(carrierName);
  });

  const orderRow = page.locator('table tbody tr').filter({
    has: page.locator('th[scope="row"]', {
      hasText: new RegExp(`^\\s*${orderReference}\\s*$`),
    }),
  });

  await test.step('Check the order status in order history', async () => {
    await page.goto('/index.php?controller=history');
    await expect(page).toHaveURL(/historia-zamowien|controller=history/);
    await expect(page.locator('.alert-danger:visible')).toHaveText([]);
    await expect(orderRow).toHaveCount(1);

    const statusBadge = orderRow.locator('span.label-pill');
    await expect(statusBadge).toBeVisible();
    await expect(statusBadge).toHaveText('Oczekiwanie na płatność przy odbiorze');
  });

  await test.step('Download the VAT invoice and attach it to the test report', async () => {
    const invoiceLink = orderRow.locator('a[href*="pdf-invoice"]');
    await expect(invoiceLink).toHaveCount(1);
    await expect(invoiceLink).toBeVisible();

    const downloadPromise = page.waitForEvent('download', { timeout: 30_000 });
    await invoiceLink.click();
    const download = await downloadPromise;

    expect(await download.failure()).toBeNull();
    const filename = download.suggestedFilename();
    expect(filename.toLowerCase()).toMatch(/\.pdf$/);

    const invoicePath = testInfo.outputPath(filename);
    await download.saveAs(invoicePath);
    const pdfBytes = await readFile(invoicePath);
    expect(pdfBytes.subarray(0, 4).toString('ascii')).toBe('%PDF');

    await testInfo.attach(filename, {
      path: invoicePath,
      contentType: 'application/pdf',
    });
  });
});
