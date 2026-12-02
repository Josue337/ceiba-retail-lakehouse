import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const baseUrl =
    process.env.RETAIL_API_URL ??
    "http://127.0.0.1:8000";

  try {
    const response = await fetch(
      `${baseUrl.replace(/\/+$/, "")}/lakehouse/status${request.nextUrl.search}`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(15000),
      }
    );

    const data: unknown = await response.json();

    return NextResponse.json(data, {
      status: response.status,
      headers: {
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json(
      {
        error: "Lakehouse monitoring unavailable",
      },
      {
        status: 503,
        headers: {
          "Cache-Control": "no-store",
        },
      }
    );
  }
}
