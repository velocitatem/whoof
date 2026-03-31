from __future__ import annotations

import torch
import torch.nn as nn


class RecoveryForecaster(nn.Module):
    def __init__(
        self, n_features: int, horizon: int = 14, hidden: int = 32, seq_len: int = 14
    ) -> None:
        super().__init__()
        self.seq_len = seq_len
        self.horizon = horizon
        self.encoder = nn.Sequential(
            nn.Conv1d(n_features, hidden, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.Conv1d(hidden, hidden, kernel_size=3, padding=1),
            nn.ReLU(),
            nn.AdaptiveAvgPool1d(1),
        )
        self.head = nn.Linear(hidden, horizon)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.encoder(x).squeeze(-1)
        return self.head(h)


class Model(nn.Module):
    def __init__(self, input_dim: int, hidden_dim: int, num_classes: int) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.ReLU(),
            nn.Linear(hidden_dim, num_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)
