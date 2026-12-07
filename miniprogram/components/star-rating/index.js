Component({
  properties: {
    value: { type: Number, value: 0 },
    readonly: { type: Boolean, value: false },
    compact: { type: Boolean, value: false },
  },
  data: { stars: [1, 2, 3, 4, 5] },
  methods: {
    choose(event) {
      if (this.data.readonly) return;
      const star = Number(event.currentTarget.dataset.star);
      const value = this.data.value === star - 0.5 ? star : star - 0.5;
      this.triggerEvent("change", { value });
    },
  },
});
