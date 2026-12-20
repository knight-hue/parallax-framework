package dev.parallax.corpus.java;

/** 令牌桶限流器（缺陷版：补桶判断与更新不是原子操作，且无条件推进基准时间）。 */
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
        long elapsedSeconds = (now - lastRefillMillis) / 1000;
        lastRefillMillis = now;
        tokens = Math.min(capacity, tokens + elapsedSeconds * refillPerSecond);
        if (tokens <= 0) {
            return false;
        }
        tokens -= 1;
        return true;
    }

    public long availableTokens() {
        return tokens;
    }
}
