import js from '@eslint/js';
import playwright from 'eslint-plugin-playwright';
import tseslint from 'typescript-eslint';

export default [
  {
    ignores: ['node_modules/**', 'playwright-report/**', 'test-results/**'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.ts'],
    ...playwright.configs['flat/recommended'],
    rules: {
      ...playwright.configs['flat/recommended'].rules,
      'playwright/no-wait-for-timeout': 'error',
      'playwright/no-networkidle': 'error',
      'playwright/no-conditional-in-test': 'off',
      'no-restricted-globals': [
        'error',
        {
          name: 'setTimeout',
          message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
        },
        {
          name: 'setInterval',
          message: 'Use Playwright auto-waiting assertions instead of fixed polling.',
        },
      ],
      'no-restricted-imports': [
        'error',
        {
          paths: [
            {
              name: 'timers',
              message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
            },
            {
              name: 'node:timers',
              message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
            },
            {
              name: 'timers/promises',
              message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
            },
            {
              name: 'node:timers/promises',
              message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
            },
          ],
        },
      ],
      'no-restricted-properties': [
        'error',
        {
          object: 'globalThis',
          property: 'setTimeout',
          message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
        },
        {
          object: 'window',
          property: 'setTimeout',
          message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
        },
        {
          object: 'global',
          property: 'setTimeout',
          message: 'Use Playwright auto-waiting assertions instead of fixed delays.',
        },
        {
          object: 'globalThis',
          property: 'setInterval',
          message: 'Use Playwright auto-waiting assertions instead of fixed polling.',
        },
        {
          object: 'window',
          property: 'setInterval',
          message: 'Use Playwright auto-waiting assertions instead of fixed polling.',
        },
        {
          object: 'global',
          property: 'setInterval',
          message: 'Use Playwright auto-waiting assertions instead of fixed polling.',
        },
      ],
    },
  },
];
