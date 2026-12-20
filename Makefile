.PHONY: run test
run:
	python3 -B service.py
test:
	ruff check service.py test_service.py mutate.py
	mypy --strict service.py test_service.py mutate.py
	python3 -B -m unittest -v
	python3 -B mutate.py
