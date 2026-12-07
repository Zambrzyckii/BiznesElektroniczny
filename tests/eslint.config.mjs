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
    },
  },
];
