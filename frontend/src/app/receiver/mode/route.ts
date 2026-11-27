import {
  simulatorModeGetResponse,
  simulatorModePostResponse,
  type SimulatorMode,
} from "@/lib/receiver";

export const dynamic = "force-dynamic";

const FEISHU_MOCK_HEALTH_URL = "http://feishu-mock:9000/health";
const FEISHU_MOCK_MODE_URL = "http://feishu-mock:9000/mode";
const UPSTREAM_TIMEOUT_MS = 3000;

export async function GET() {
  return simulatorModeGetResponse(process.env.AUTH_MODE, () =>
    fetch(FEISHU_MOCK_HEALTH_URL, {
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    }),
  );
}

export async function POST(request: Request) {
  return simulatorModePostResponse(
    request,
    process.env.AUTH_MODE,
    (mode: SimulatorMode) =>
      fetch(FEISHU_MOCK_MODE_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode }),
        cache: "no-store",
        signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
      }),
  );
}
