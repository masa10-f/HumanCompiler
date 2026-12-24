const nextJest = require('next/jest')

const createJestConfig = nextJest({
  // Provide the path to your Next.js app to load next.config.js and .env files
  dir: './',
})

// Add any custom config to be passed to Jest
const customJestConfig = {
  setupFilesAfterEnv: ['<rootDir>/jest.setup.js'],
  moduleNameMapper: {
    // Handle module aliases
    '^@/(.*)$': '<rootDir>/src/$1',
  },
  testEnvironment: 'jest-environment-jsdom',
  testPathIgnorePatterns: [
    '<rootDir>/node_modules/',
    '<rootDir>/.next/',
    '<rootDir>/src/hooks/__tests__/__mocks__/',
    '<rootDir>/src/hooks/__tests__/helpers/',
  ],
  collectCoverageFrom: [
    'src/**/*.{js,jsx,ts,tsx}',
    '!src/**/*.d.ts',
    '!src/**/index.ts',
  ],
}

// react-markdown, remark-gfm and what they are built from ship only as ES
// modules, which Jest cannot require before Node 24.9: compile them.
const ESM_PACKAGES = [
  'react-markdown', 'remark-', 'rehype-', 'unified', 'vfile', 'bail', 'trough',
  'is-plain-obj', 'devlop', 'mdast-', 'micromark', 'hast-', 'unist-', 'estree-util-',
  'property-information', 'html-url-attributes', 'space-separated-tokens',
  'comma-separated-tokens', 'decode-named-character-reference', 'character-entities',
  'ccount', 'escape-string-regexp', 'markdown-table', 'longest-streak', 'zwitch',
  'trim-lines',
].join('|')

// next/jest builds its config asynchronously, and ignores all of node_modules.
module.exports = async () => {
  const config = await createJestConfig(customJestConfig)()
  return {
    ...config,
    transformIgnorePatterns: [
      // The first node_modules is pnpm's store; the package comes after the last.
      `/node_modules/(?!.*/node_modules/)(?!(${ESM_PACKAGES}))`,
      '^.+\\.module\\.(css|sass|scss)$',
    ],
  }
}
