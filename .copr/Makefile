srpm:
	mkdir -p $(outdir)
	git archive --format=tar.gz --prefix=peyk-1.0.12/ HEAD -o peyk-1.0.12.tar.gz
	rpmbuild -bs packaging/linux/peyk.spec --define "_sourcedir $(CURDIR)" --define "_srcrpmdir $(outdir)"
