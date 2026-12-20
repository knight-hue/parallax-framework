package dev.parallax.corpus.reference;

import java.util.HashMap;
import java.util.Map;

/** 账户余额服务（设防参考版：transfer 先校验余额）。 */
public class Account {
    private final Map<String, Long> balances = new HashMap<>();

    public void deposit(String owner, long amount) {
        if (amount <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
        balances.put(owner, balanceOf(owner) + amount);
    }

    public void transfer(String from, String to, long amount) {
        long fromBalance = balanceOf(from);
        if (fromBalance < amount) {
            throw new IllegalStateException("insufficient balance");
        }
        balances.put(from, fromBalance - amount);
        balances.put(to, balanceOf(to) + amount);
    }

    public long balanceOf(String owner) {
        return balances.getOrDefault(owner, 0L);
    }
}
