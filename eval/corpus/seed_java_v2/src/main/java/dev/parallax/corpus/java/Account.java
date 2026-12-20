package dev.parallax.corpus.java;

import java.util.HashMap;
import java.util.Map;

/** 账户余额服务（缺陷版：transfer 未校验余额是否充足）。 */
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
        balances.put(from, fromBalance - amount);
        balances.put(to, balanceOf(to) + amount);
    }

    public long balanceOf(String owner) {
        return balances.getOrDefault(owner, 0L);
    }
}
