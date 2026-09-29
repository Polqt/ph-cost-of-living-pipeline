FROM apache/airflow:3.3.2-python3.13

USER root
WORKDIR /opt/airflow/project

COPY --chown=airflow:0 src ./src
COPY --chown=airflow:0 dbt ./dbt
COPY --chown=airflow:0 docker/airflow/app-requirements.txt /tmp/app-requirements.txt
COPY --chown=airflow:0 docker/airflow/dbt-requirements.txt /tmp/dbt-requirements.txt

ENV PYTHONPATH=/opt/airflow/project/src

USER airflow

RUN pip install --no-cache-dir --no-deps --require-hashes -r /tmp/app-requirements.txt \
    && python -m venv /home/airflow/dbt-venv \
    && /home/airflow/dbt-venv/bin/pip install --no-cache-dir --require-hashes -r /tmp/dbt-requirements.txt

USER root
RUN ln -s /home/airflow/dbt-venv/bin/dbt /usr/local/bin/dbt

USER airflow
