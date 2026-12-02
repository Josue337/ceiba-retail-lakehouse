import { NextRequest, NextResponse } from "next/server";

export async function GET(request: NextRequest) {
  const baseUrl =
    process.env.RETAIL_API_URL ?? "http://127.0.0.1:8000";

  try {
    const url = new URL(`${baseUrl.replace(/\/+$/, "")}/sales/customers`);

    url.search = request.nextUrl.search;

    const response = await fetch(url, {
      cache: "no-store",
      signal: AbortSignal.timeout(15000),
    });

    const data = await response.json();

    return NextResponse.json(data, {
      status: response.status,
      headers: {
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json(
      { error: "Sales API unavailable" },
      { status: 503 }
    );
  }
}
