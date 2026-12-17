# Сторонние компоненты образа RAG-006

Пакеты устанавливаются с оригинальными метаданными, лицензиями и уведомлениями в site-packages. Сохраняйте их при распространении образа.

- pymorphy3 2.0.6, Danylo Halaiko и авторы pymorphy2, MIT. [Релиз](https://pypi.org/project/pymorphy3/2.0.6/)
- dawg2-python 0.9.0, Mikhail Korobov и участники, MIT. [Релиз](https://pypi.org/project/dawg2-python/0.9.0/)
- pymorphy3-dicts-ru 2.4.417150.4580142, Danylo Halaiko и участники, код упаковки MIT. METADATA этой версии отдельно указывает CC BY-SA 3.0 для словарных данных. В data/meta.json указаны opencorpora.org, версия 0.92, ревизия 417150. Образ использует готовый словарь без изменений. При передаче укажите авторство участников OpenCorpora, ссылку на источник и лицензию; для адаптированных данных отметьте изменения и распространите их на условиях ShareAlike. [Пакет](https://pypi.org/project/pymorphy3-dicts-ru/2.4.417150.4580142/) · [OpenCorpora](https://opencorpora.org/) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)
- NLTK 3.9.2, NLTK Project, Apache License 2.0. Используется класс RussianStemmer, поставляемый пакетом. См. также AUTHORS.md дистрибутива для атрибуций стеммеров. [Релиз](https://pypi.org/project/nltk/3.9.2/)
- Базовый образ сохраняет условия собственной поставки Dify и её зависимостей. [Зафиксированный исходный код](https://github.com/langgenius/dify/tree/ec871819e46de82f2f9ee33a71a61d96a58bdb37)
