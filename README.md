# DETECTOR DE ISOLANTES

Aplicação desktop para aquisição, histórico e análise metrológica de medições de capacitância e permissividade relativa de materiais isolantes.

O projeto combina uma interface em Python/PySide6 com um firmware para Arduino. As medições podem ser armazenadas localmente, analisadas por série e exportadas para CSV ou Excel.

## Recursos

- Conexão serial com o Arduino em 115200 baud.
- Calibração de zero, referência de capacitância e ganho.
- Medição direta de capacitância (pF).
- Estimativa de permissividade relativa por comparação com o ar.
- Histórico local em SQLite, organizado por séries e materiais.
- Estatísticas de série: média, mediana, dispersão, CV, viés, MAE e RMSE.
- Exportação do histórico para CSV e Excel.
- Inserção manual de medições, mesmo sem o Arduino conectado.
- Firmware com filtragem robusta de amostras e gravação da calibração na EEPROM.

## Estrutura

```text
.
├── app.py
├── requirements.txt
├── medicoes.xlsx
├── medicoes_eva.xlsx
├── medicoes_plastico.xlsx
└── Arduino_Identificador_Isolantes_V7/
    └── Identificador_Isolantes_V7.ino
```

## Instalação

Requisitos: Python 3.10 ou superior, Linux e uma placa Arduino compatível com o firmware.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Feche o monitor serial da IDE do Arduino antes de conectar pela aplicação. Em distribuições Linux, o usuário pode precisar ter acesso à porta serial:

```bash
sudo usermod -aG dialout "$USER"
```

Depois, encerre e abra novamente a sessão do sistema.

## Uso básico

1. Grave `Arduino_Identificador_Isolantes_V7/Identificador_Isolantes_V7.ino` na placa.
2. Conecte a placa e selecione a porta serial na aplicação.
3. Com os terminais abertos e sem capacitor conectado, execute **Zerar** (`z`).
4. Para capacitância, conecte um padrão conhecido e execute a calibração de referência, como `k100` para 100 pF.
5. Para permissividade relativa, execute **Referência** (`a`) com a geometria de ar definida e mantenha a mesma área e distância ao medir o material.
6. Informe o material, a grandeza e a quantidade de repetições; depois execute uma medição ou uma série.

O banco SQLite é salvo em `~/.identificador_isolantes.sqlite3`. Use as abas de histórico, estatística e metrologia para consultar e exportar os resultados.

## Comandos do firmware

| Comando | Função |
| --- | --- |
| `z` | Mede e salva o zero/parasitagem |
| `k100` | Calibra o ganho usando um padrão de 100 pF |
| `a` | Mede e salva a referência de ar ou capacitor de teste |
| `v` | Mede capacitância direta |
| `m` | Mede o material e calcula εr |
| `c` / `p` | Inicia / para o monitoramento contínuo |
| `s` | Exibe o estado da calibração |
| `g` | Grava zero e ganho na EEPROM |
| `r` | Apaga a calibração |
| `h` | Exibe o menu |

## Observações

- A interface registra as médias retornadas pelo Arduino; as amostras internas são processadas no firmware.
- Não misture séries com padrões, configurações ou condições geométricas diferentes.
- As faixas de materiais são indicativas e não constituem certificação metrológica.
- O fundo de escala informado na interface é uma referência do operador e não é validado pelo hardware.

## Licença

Nenhuma licença foi definida ainda para este projeto.
