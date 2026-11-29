import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => cleanup());

// Components that import "server-only" are exercised through their pure parts in tests.
vi.mock("server-only", () => ({}));
