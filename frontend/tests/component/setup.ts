import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

vi.mock('../../src/features/authentication/api/authApi')
vi.mock('../../src/features/requester/api/requesterApi')

afterEach(cleanup)
