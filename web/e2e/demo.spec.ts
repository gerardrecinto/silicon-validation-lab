import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

test('rejected build leads to cited evidence, with no accessibility violations or sideways scroll', async ({ page }) => {
  const errors: string[] = [];
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  await page.goto('/');
  await expect(page.getByRole('heading', { name: /Quality gate: rejected/ })).toBeVisible();
  await page.getByRole('button', { name: /failed margin/ }).first().click();
  await expect(page.getByText(/Suggested cause:/)).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  expect(errors).toEqual([]);
});
