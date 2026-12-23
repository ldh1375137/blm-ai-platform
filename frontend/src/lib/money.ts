export const formatMoney = (value: string | number) => Number(value).toLocaleString('zh-CN', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
});
