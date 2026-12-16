#!/bin/sh
set -e

until mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"; do
    echo "waiting for minio..."
    sleep 1
done

mc mb -p local/s3private local/s3public
printf 'hello from minio\n' > /tmp/hello.txt
mc cp /tmp/hello.txt local/s3private/hello.txt
mc cp /tmp/hello.txt local/s3public/hello.txt
mc anonymous set download local/s3public
