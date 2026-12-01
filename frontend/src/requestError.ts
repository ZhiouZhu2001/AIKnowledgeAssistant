export function formatResponseError(response: Response, message: string): string {
    const requestId = response.headers.get('X-Request-ID')
    return requestId ? `${message} Request ID: ${requestId}` : message
}