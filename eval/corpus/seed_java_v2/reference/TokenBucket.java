package dev.parallax.corpus.reference;

/** 令牌桶限流器（设防参考版：同步块 + 只推进已消耗的整秒）。 */
public class TokenBucket {
    private final int capacity;
    private final long refillPerSecond;
    private long tokens;
    private long lastRefillMillis;

    public TokenBucket(int capacity, long refillPerSecond, long nowMillis) {
        this.capacity = capacity;
        this.refillPerSecond = refillPerSecond;
        this.tokens = capacity;
        this.lastRefillMillis = nowMillis;
    }

    public boolean tryAcquire() {
        long now = System.currentTimeMillis();
        synchronized (this) {
            long elapsedSeconds = (now - lastRefillMillis) / 1000;
            lastRefillMillis += elapsedSeconds * 1000;
            tokens = Math.max(0, Math.min(capacity, tokens + elapsedSeconds * refillPerSecond));
            if (tokens <= 0) {
                return false;
            }
            tokens -= 1;
            return true;
        }
    }

    public long availableTokens() {
        return tokens;
    }
}
